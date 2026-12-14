// Verify that assembling replacement classes changes only the planned methods/fields.
import com.android.tools.smali.dexlib2.dexbacked.DexBackedDexFile;
import com.android.tools.smali.dexlib2.iface.ClassDef;
import java.nio.*;
import java.nio.file.*;
import java.util.*;
import java.util.regex.*;
import java.util.zip.*;

public class DexPatchAudit {
    static Map<String,String> methods(String text) {
        Map<String,String> result = new TreeMap<>();
        Matcher matcher = Pattern.compile("(?ms)^\\.method ([^\\n]+)\\n.*?^\\.end method$").matcher(text);
        while (matcher.find()) {
            String header = matcher.group(1);
            String signature = header.substring(header.lastIndexOf(' ') + 1);
            if (result.put(signature, matcher.group()) != null) throw new IllegalStateException("Duplicate method");
        }
        return result;
    }
    public static void main(String[] args) throws Exception {
        Map<String,Set<String>> allowed = new TreeMap<>();
        allowed.put("Lcom/android/server/am/psc/ProcessRecordInternal;", Set.of("setCurrentSchedulingGroup(I)V"));
        allowed.put("Lcom/android/server/biometrics/SemBiometricFeature;", Set.of("<clinit>()V"));
        Map<String,String> addedFields = new TreeMap<>();
        Map<String,String> newClasses = new TreeMap<>();
        if (args.length == 3) {
            allowed.clear();
            for (String line : Files.readAllLines(Paths.get(args[2]))) {
                String[] columns = line.split("\t", -1);
                if ((columns.length != 3 && columns.length != 4) || !columns[0].startsWith("L") || columns[1].isEmpty())
                    throw new IllegalStateException("Invalid audit plan row");
                if (allowed.put(columns[0], new HashSet<>(Arrays.asList(columns[1].split("\\|")))) != null)
                    throw new IllegalStateException("Duplicate audit class");
                if (!columns[2].isEmpty()) {
                    if (!columns[2].startsWith(".field ")) throw new IllegalStateException("Invalid added field");
                    addedFields.put(columns[0], columns[2]);
                }
                if (columns.length == 4 && !columns[3].isEmpty()) {
                    if (!columns[3].matches("[0-9a-f]{64}") || !columns[1].equals("*"))
                        throw new IllegalStateException("New class needs exact canonical hash");
                    newClasses.put(columns[0], columns[3]);
                }
            }
        }
        Map<String,ClassDef> replacements = new TreeMap<>();
        for (ClassDef cls : new DexBackedDexFile(null, Files.readAllBytes(Paths.get(args[1]))).getClasses())
            replacements.put(cls.getType(), cls);
        if (!replacements.keySet().equals(allowed.keySet())) throw new IllegalStateException("Unexpected class edits");
        Set<String> checked = new HashSet<>();
        for (String name : newClasses.keySet()) {
            if (!DexRoundTrip.digest(DexRoundTrip.canonical(replacements.get(name))).equals(newClasses.get(name)))
                throw new IllegalStateException("New class hash mismatch");
            checked.add(name);
            System.out.println("PASS new class " + name + " exact canonical hash");
        }
        try (ZipFile zip = new ZipFile(args[0])) {
            for (ZipEntry entry : Collections.list(zip.entries())) {
                if (!entry.getName().matches("classes[0-9]*\\.dex")) continue;
                byte[] bytes = zip.getInputStream(entry).readAllBytes();
                ByteBuffer buffer = ByteBuffer.wrap(bytes).order(ByteOrder.LITTLE_ENDIAN);
                for (int offset = 0; offset < bytes.length; offset += buffer.getInt(offset + 32)) {
                    for (ClassDef cls : new DexRoundTrip.Member(bytes, offset).getClasses()) {
                        if (newClasses.containsKey(cls.getType())) throw new IllegalStateException("New class already exists in source");
                        if (!replacements.containsKey(cls.getType())) continue;
                        String before = DexRoundTrip.canonical(cls);
                        String after = DexRoundTrip.canonical(replacements.get(cls.getType()));
                        Map<String,String> oldMethods = methods(before), newMethods = methods(after);
                        if (!oldMethods.keySet().equals(newMethods.keySet())) throw new IllegalStateException("Method set changed");
                        for (String method : oldMethods.keySet()) {
                            boolean changed = !oldMethods.get(method).equals(newMethods.get(method));
                            if (changed != allowed.get(cls.getType()).contains(method))
                                throw new IllegalStateException("Unexpected changed/unchanged method " + cls.getType() + method);
                            before = before.replace(oldMethods.get(method), "");
                            after = after.replace(newMethods.get(method), "");
                        }
                        if (!oldMethods.keySet().containsAll(allowed.get(cls.getType())))
                            throw new IllegalStateException("Planned method absent");
                        String field = addedFields.get(cls.getType());
                        if (field != null) {
                            if (before.contains(field) || after.indexOf(field) != after.lastIndexOf(field)
                                    || !after.contains(field)) throw new IllegalStateException("Added field mismatch");
                            after = after.replace(field, "");
                        }
                        for (String heading : List.of("# static fields", "# instance fields", "# direct methods", "# virtual methods")) {
                            before = before.replace("\n" + heading + "\n", "\n");
                            after = after.replace("\n" + heading + "\n", "\n");
                        }
                        before = before.replaceAll("\\n{3,}", "\n\n");
                        after = after.replaceAll("\\n{3,}", "\n\n");
                        if (!before.equals(after)) throw new IllegalStateException("Fields/class metadata changed: " + cls.getType());
                        checked.add(cls.getType());
                        System.out.println("PASS " + cls.getType() + " only " + allowed.get(cls.getType()));
                    }
                }
            }
        }
        if (!checked.equals(allowed.keySet())) throw new IllegalStateException("Missing class audit");
        // Optional canonical rendering for diagnosing a formatter encoding change.
        if (args.length == 4) Files.writeString(Paths.get(args[3]), DexRoundTrip.canonical(replacements.get(args[2])));
    }
}
