import com.android.tools.smali.dexlib2.dexbacked.DexBackedDexFile;
import com.android.tools.smali.dexlib2.iface.ClassDef;
import java.nio.file.*;

public class DexExportSingle {
    public static void main(String[] args) throws Exception {
        DexBackedDexFile dex = new DexBackedDexFile(null, Files.readAllBytes(Paths.get(args[0])));
        if (dex.getClasses().size() != 1) throw new IllegalStateException("Expected exactly one helper class");
        ClassDef cls = dex.getClasses().iterator().next();
        if (!cls.getType().equals(args[1])) throw new IllegalStateException("Unexpected helper descriptor");
        Path output = Paths.get(args[2]);
        if (Files.exists(output)) throw new IllegalStateException("Refuse overwrite");
        Files.writeString(output, DexRoundTrip.canonical(cls));
        System.out.println(DexRoundTrip.digest(DexRoundTrip.canonical(cls)));
    }
}
