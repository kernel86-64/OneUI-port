# Source this file for the locally downloaded host tools.
raven_project_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
export JAVA_HOME="$raven_project_root/tools/jdk17"
export ANDROID_NDK_ROOT="$raven_project_root/tools/ndk/android-ndk-r23b"
export APKTOOL_JAR="$raven_project_root/tools/apktool.jar"
export DEX_TOOL_CLASSES="$raven_project_root/out/dex-tools"
export PATH="$raven_project_root/tools/host/usr/bin:$JAVA_HOME/bin:$ANDROID_NDK_ROOT/toolchains/llvm/prebuilt/linux-x86_64/bin:$raven_project_root/tools:$PATH"
