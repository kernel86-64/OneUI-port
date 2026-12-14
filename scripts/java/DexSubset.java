// Read-only, selected-class disassembly for donor audits with Apktool 2.12.1.
import com.android.tools.smali.baksmali.Baksmali;
import com.android.tools.smali.baksmali.BaksmaliOptions;
import com.android.tools.smali.dexlib2.dexbacked.DexBackedDexFile;
import com.android.tools.smali.dexlib2.iface.ClassDef;
import com.android.tools.smali.util.ClassFileNameHandler;
import java.io.*;
import java.lang.reflect.Method;
import java.nio.file.*;
import java.nio.*;
import java.util.*;
import java.util.regex.Pattern;
import java.util.zip.*;

public class DexSubset {
    public static void main(String[] args) throws Exception {
        if (args.length != 3) throw new IllegalArgumentException("archive output descriptor-regex");
        Path output = Paths.get(args[1]);
        Files.createDirectory(output);
        Pattern pattern = Pattern.compile(args[2]);
        Method disassemble = Baksmali.class.getMethod("access$000", ClassDef.class,
                ClassFileNameHandler.class, BaksmaliOptions.class);
        try (ZipFile zip = new ZipFile(args[0]);
             BufferedWriter index = Files.newBufferedWriter(output.resolve("classes.tsv"))) {
            for (ZipEntry entry : Collections.list(zip.entries())) {
                if (!entry.getName().matches("classes[0-9]*\\.dex")) continue;
                if (entry.getSize() < 0 || entry.getSize() > 128*1024*1024)
                    throw new IOException("DEX size exceeds audit bound");
                byte[] bytes;
                try (InputStream stream = zip.getInputStream(entry)) { bytes = stream.readAllBytes(); }
                ByteBuffer header = ByteBuffer.wrap(bytes).order(ByteOrder.LITTLE_ENDIAN);
                int offset = 0, number = 0;
                while (offset < bytes.length) {
                    if (bytes.length - offset < 112) throw new IOException("Truncated DEX header");
                    int size = header.getInt(offset + 32);
                    int headerSize = header.getInt(offset + 36);
                    boolean container = bytes[offset + 4] == '0' && bytes[offset + 5] == '4'
                            && bytes[offset + 6] == '1';
                    if (size < headerSize || size > bytes.length - offset)
                        throw new IOException("Invalid DEX length");
                    if (container && (headerSize != 120 || header.getInt(offset + 112) != bytes.length
                            || header.getInt(offset + 116) != offset))
                        throw new IOException("Invalid DEX 041 container");
                    if (!container && (offset != 0 || size != bytes.length))
                        throw new IOException("Unexpected non-container DEX layout");
                    // DEX 041 offsets refer to the whole container, including shared data.
                    DexBackedDexFile dex = new DexBackedDexFile(null, bytes, 0, true, offset);
                    String logical = entry.getName() + "-" + number++;
                    File directory = output.resolve(logical).toFile();
                    if (!directory.mkdir()) throw new IOException("Cannot create DEX directory");
                    ClassFileNameHandler names = new ClassFileNameHandler(directory);
                    System.out.println(logical + " offset=" + offset + " bytes=" + size
                            + " classes=" + dex.classCount);
                    for (int i = 0; i < dex.classCount; i++) {
                        ClassDef cls = (ClassDef)dex.classSection.get(i);
                        if (!pattern.matcher(cls.getType()).find()) continue;
                        index.write(logical + "\t" + cls.getType() + "\n");
                        if (!Boolean.TRUE.equals(disassemble.invoke(null, cls, names, new BaksmaliOptions())))
                            throw new IOException("Cannot disassemble " + cls.getType());
                    }
                    offset += size;
                }
            }
        }
    }
}
