// DEX 041 container -> standalone DEX 039 prerequisite, with full smali comparison.
import com.android.tools.smali.baksmali.Adaptors.ClassDefinition;
import com.android.tools.smali.baksmali.BaksmaliOptions;
import com.android.tools.smali.baksmali.formatter.BaksmaliWriter;
import com.android.tools.smali.dexlib2.Opcodes;
import com.android.tools.smali.dexlib2.dexbacked.DexBackedDexFile;
import com.android.tools.smali.dexlib2.iface.ClassDef;
import com.android.tools.smali.dexlib2.writer.io.FileDataStore;
import com.android.tools.smali.dexlib2.writer.pool.DexPool;
import java.io.*;
import java.nio.*;
import java.nio.file.*;
import java.security.MessageDigest;
import java.util.*;
import java.util.zip.*;

public class DexRoundTrip {
    static class Member extends DexBackedDexFile {
        Member(byte[] bytes, int offset) { super(null, bytes, 0, true, offset); }
    }
    static String canonical(ClassDef cls) throws Exception {
        BaksmaliOptions options = new BaksmaliOptions();
        options.sequentialLabels = true;
        StringWriter text = new StringWriter();
        ClassDefinition definition = new ClassDefinition(options, cls);
        BaksmaliWriter writer = new BaksmaliWriter(text);
        definition.writeTo(writer);
        writer.flush();
        if (definition.hadValidationErrors()) throw new IOException("Invalid class " + cls.getType());
        // DEX may omit trailing static initial values equal to Java defaults.
        // DexPool does this losslessly; compare absent and explicit defaults alike.
        StringBuilder normalized = new StringBuilder();
        Map<Character,String> defaults = Map.of('Z', "false", 'B', "0x0t", 'S', "0x0s",
                'C', "'\\u0000'", 'I', "0x0", 'J', "0x0L", 'F', "0.0f", 'D', "0.0");
        for (String line : text.toString().split("\n", -1)) {
            // String-table relocation can require the wider index encoding.
            if (line.stripLeading().startsWith("const-string/jumbo "))
                line = line.replaceFirst("const-string/jumbo ", "const-string ");
            // A missing hidden-API restriction entry is the unrestricted (zero)
            // value. DexPool can emit that zero explicitly when another member
            // needs the section; baksmali prints its legacy name "whitelist".
            if (line.startsWith(".method ") || line.startsWith(".field "))
                line = line.replace(" whitelist ", " ");
            int equals = line.indexOf(" = "), colon = line.lastIndexOf(':');
            if (line.startsWith(".field ") && line.contains(" static ") && equals > colon && colon > 0) {
                char type = line.charAt(colon + 1);
                String value = line.substring(equals + 3);
                String zero = (type == 'L' || type == '[') ? "null" : defaults.get(type);
                if (value.equals(zero)) line = line.substring(0, equals);
            }
            normalized.append(line).append('\n');
        }
        return normalized.toString();
    }
    static String digest(String text) throws Exception {
        return HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256")
                .digest(text.getBytes(java.nio.charset.StandardCharsets.UTF_8)));
    }
    public static void main(String[] args) throws Exception {
        if (args.length < 2 || args.length > 4)
            throw new IllegalArgumentException("input.jar new-output-directory [replacement-classes.dex [explicit-new-classes.txt]]");
        Path output = Paths.get(args[1]);
        Files.createDirectory(output);
        Set<String> allClasses = new HashSet<>();
        Map<String,ClassDef> replacements = new TreeMap<>();
        Set<String> usedReplacements = new HashSet<>();
        Set<String> newClasses = new TreeSet<>();
        if (args.length == 4) {
            newClasses.addAll(Files.readAllLines(Paths.get(args[3])));
            if (newClasses.isEmpty() || newClasses.contains("")) throw new IOException("Empty new-class plan");
        }
        if (args.length >= 3) {
            DexBackedDexFile patches = new DexBackedDexFile(null, Files.readAllBytes(Paths.get(args[2])));
            for (ClassDef cls : patches.getClasses()) replacements.put(cls.getType(), cls);
            if (replacements.isEmpty()) throw new IOException("No replacement classes");
        }
        int members = 0;
        try (ZipFile zip = new ZipFile(args[0]);
             BufferedWriter hashes = Files.newBufferedWriter(output.resolve("classes.sha256.tsv"))) {
            String lastDex = null;
            for (ZipEntry candidate : Collections.list(zip.entries()))
                if (candidate.getName().matches("classes[0-9]*\\.dex")) lastDex = candidate.getName();
            for (ZipEntry entry : Collections.list(zip.entries())) {
                if (!entry.getName().matches("classes[0-9]*\\.dex")) continue;
                if (entry.getSize() < 112 || entry.getSize() > 128*1024*1024)
                    throw new IOException("DEX input exceeds bounds");
                byte[] bytes;
                try (InputStream stream = zip.getInputStream(entry)) { bytes = stream.readAllBytes(); }
                ByteBuffer header = ByteBuffer.wrap(bytes).order(ByteOrder.LITTLE_ENDIAN);
                int offset = 0;
                while (offset < bytes.length) {
                    if (bytes.length - offset < 112) throw new IOException("Truncated DEX");
                    int size = header.getInt(offset + 32), headerSize = header.getInt(offset + 36);
                    boolean container = bytes[offset + 4] == '0' && bytes[offset + 5] == '4'
                            && bytes[offset + 6] == '1';
                    if (size < headerSize || size > bytes.length - offset)
                        throw new IOException("Invalid logical DEX size");
                    if (container && (headerSize != 120 || header.getInt(offset + 112) != bytes.length
                            || header.getInt(offset + 116) != offset))
                        throw new IOException("Invalid DEX container header");
                    if (!container && (offset != 0 || size != bytes.length))
                        throw new IOException("Invalid standalone DEX");
                    Member original = new Member(bytes, offset);
                    DexPool pool = new DexPool(Opcodes.forDexVersion(39));
                    TreeMap<String,String> before = new TreeMap<>();
                    for (ClassDef cls : original.getClasses()) {
                        if (!allClasses.add(cls.getType())) throw new IOException("Duplicate class " + cls.getType());
                        ClassDef expected = replacements.getOrDefault(cls.getType(), cls);
                        if (expected != cls) usedReplacements.add(cls.getType());
                        before.put(cls.getType(), digest(canonical(expected)));
                        pool.internClass(expected);
                    }
                    // The donor's last logical member has ample ID space;
                    // earlier members can be close to the 65536-reference cap.
                    if (offset + size == bytes.length && entry.getName().equals(lastDex)) {
                        for (String name : newClasses) {
                            ClassDef cls = replacements.get(name);
                            if (cls == null || !allClasses.add(name)) throw new IOException("Missing/duplicate new class " + name);
                            before.put(name, digest(canonical(cls)));
                            usedReplacements.add(name);
                            pool.internClass(cls);
                        }
                    }
                    String name = "classes" + (members == 0 ? "" : members + 1) + ".dex";
                    Path candidate = output.resolve(name + ".candidate");
                    FileDataStore store = new FileDataStore(candidate.toFile());
                    try { pool.writeTo(store); } finally { store.close(); }
                    byte[] rebuiltBytes = Files.readAllBytes(candidate);
                    if (!Arrays.equals(Arrays.copyOfRange(rebuiltBytes, 0, 8), new byte[]{'d','e','x','\n','0','3','9',0})
                            || ByteBuffer.wrap(rebuiltBytes).order(ByteOrder.LITTLE_ENDIAN).getInt(36) != 112)
                        throw new IOException("Writer did not produce standalone DEX 039");
                    DexBackedDexFile rebuilt = new DexBackedDexFile(null, rebuiltBytes);
                    TreeMap<String,String> after = new TreeMap<>();
                    for (ClassDef cls : rebuilt.getClasses()) {
                        String rendered = canonical(cls);
                        String actual = digest(rendered);
                        after.put(cls.getType(), actual);
                        if (!actual.equals(before.get(cls.getType()))) {
                            Files.writeString(output.resolve("mismatch-rebuilt.smali"), rendered);
                            for (ClassDef old : original.getClasses()) if (old.getType().equals(cls.getType()))
                                Files.writeString(output.resolve("mismatch-original.smali"), canonical(replacements.getOrDefault(old.getType(), old)));
                            throw new IOException("Canonical class changed: " + cls.getType());
                        }
                    }
                    if (!before.equals(after)) throw new IOException("Class set changed");
                    for (Map.Entry<String,String> item : before.entrySet())
                        hashes.write(name + "\t" + item.getKey() + "\t" + item.getValue() + "\n");
                    Files.move(candidate, output.resolve(name));
                    System.out.println("PASS " + name + " offset=" + offset + " classes=" + before.size()
                            + " bytes=" + rebuiltBytes.length);
                    members++;
                    offset += size;
                }
            }
        }
        if (members == 0) throw new IOException("No DEX entries");
        if (!usedReplacements.equals(replacements.keySet())) throw new IOException("Replacement class absent from source");
        Files.writeString(output.resolve("verified.json"), "{\"passed\":true,\"members\":" + members
                + ",\"classes\":" + allClasses.size()
                + ",\"replacement_classes\":" + usedReplacements.size()
                + ",\"explicit_new_classes\":" + newClasses.size()
                + ",\"comparison\":\"SHA256 of full canonical smali; sequential labels; static defaults, unrestricted hidden-API zero and const-string index width normalized\","
                + "\"android_runtime_tested\":false}\n");
    }
}
