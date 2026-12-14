// Inspect selected actual donor APIs without assembling or modifying a DEX.
import com.android.tools.smali.dexlib2.iface.*;
import java.nio.*;
import java.nio.file.*;
import java.util.*;
import java.util.regex.*;
import java.util.zip.*;

public class DexApiAudit {
    public static void main(String[] args) throws Exception {
        Pattern selection = Pattern.compile(args[1]);
        List<String> rows = new ArrayList<>();
        Set<String> definitions = new HashSet<>();
        for (int file = 2; file < args.length; file++) {
            try (ZipFile zip = new ZipFile(args[file])) {
                for (ZipEntry entry : Collections.list(zip.entries())) {
                    if (!entry.getName().matches("classes[0-9]*\\.dex")) continue;
                    if (entry.getSize() < 112 || entry.getSize() > 128*1024*1024)
                        throw new IllegalStateException("DEX audit input out of bounds");
                    byte[] bytes;
                    try (java.io.InputStream input = zip.getInputStream(entry)) { bytes = input.readAllBytes(); }
                    ByteBuffer header = ByteBuffer.wrap(bytes).order(ByteOrder.LITTLE_ENDIAN);
                    int offset = 0;
                    while (offset < bytes.length) {
                        int size = header.getInt(offset + 32);
                        if (size < 112 || size > bytes.length - offset) throw new IllegalStateException("Invalid DEX length");
                        DexRoundTrip.Member dex = new DexRoundTrip.Member(bytes, offset);
                        for (ClassDef cls : dex.getClasses()) {
                            if (!selection.matcher(cls.getType()).matches()) continue;
                            if (!definitions.add(cls.getType())) throw new IllegalStateException("Duplicate target class");
                            rows.add("CLASS\t" + cls.getType() + "\t" + cls.getAccessFlags() + "\t" + cls.getSuperclass());
                            for (Field field : cls.getFields())
                                rows.add("FIELD\t" + cls.getType() + "\t" + field.getName() + ":" + field.getType() + "\t" + field.getAccessFlags());
                            for (Method method : cls.getMethods()) {
                                StringBuilder signature = new StringBuilder(method.getName()).append('(');
                                for (CharSequence type : method.getParameterTypes()) signature.append(type);
                                signature.append(')').append(method.getReturnType());
                                rows.add("METHOD\t" + cls.getType() + "\t" + signature + "\t" + method.getAccessFlags());
                            }
                        }
                        offset += size;
                    }
                }
            }
        }
        Collections.sort(rows);
        Files.write(Paths.get(args[0]), rows);
        System.out.println("Selected actual classes=" + definitions.size() + " members=" + rows.size());
    }
}
