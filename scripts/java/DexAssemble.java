import com.android.tools.smali.smali.Smali;
import com.android.tools.smali.smali.SmaliOptions;
import java.nio.file.*;

public class DexAssemble {
    public static void main(String[] args) throws Exception {
        if (args.length != 2) throw new IllegalArgumentException("smali-directory new-output.dex");
        Path output = Paths.get(args[1]);
        if (Files.exists(output)) throw new IllegalArgumentException("Output exists");
        SmaliOptions options = new SmaliOptions();
        options.apiLevel = 28;
        options.jobs = 2;
        options.verboseErrors = true;
        options.outputDexFile = output.toString();
        if (!Smali.assemble(options, args[0])) throw new IllegalStateException("Assembly failed");
        byte[] bytes = Files.readAllBytes(output);
        if (bytes[4] != '0' || bytes[5] != '3' || bytes[6] != '9')
            throw new IllegalStateException("Expected standalone DEX 039");
    }
}
