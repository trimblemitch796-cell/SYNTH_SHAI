import javax.tools.ToolProvider;
import java.nio.file.Files;
import java.nio.file.Path;
class Run {
    public static void main(String[] args) throws Exception {
        Path out=Files.createTempDirectory("shai-gate");
        int code=ToolProvider.getSystemJavaCompiler().run(null,null,null,
            "-source","8","-target","8","-Xlint:-options","-encoding","UTF-8","-d",out.toString(),
            "FullPromptGate.java","GateTest.java");
        if(code!=0) throw new AssertionError("Compilation failed");
        try {
            int result=new ProcessBuilder(Path.of(System.getProperty("java.home"),"bin","java").toString(),
                "-cp",out.toString(),"org.tuuwanasavi.synthshai.GateTest").inheritIO().start().waitFor();
            if(result!=0) throw new AssertionError("Tests failed");
        } finally {
            try(var files=Files.walk(out)) {
                for(Path p:files.sorted(java.util.Comparator.reverseOrder()).toArray(Path[]::new))
                    Files.delete(p);
            }
        }
    }
}
