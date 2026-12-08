// Ghidra 12 去掉了 DecompileFunction.java，这里自带一个：把所有函数反编译成 C 写进文件。
// 用法（导入并分析一次）：
//   ghidra-analyze /tmp/proj p1 -import ./chall \
//     -scriptPath <此脚本所在目录> -postScript DecompileAll.java /tmp/proj/all.c
// 之后对已有工程只跑脚本：
//   ghidra-analyze /tmp/proj p1 -process chall -noanalysis \
//     -scriptPath <此目录> -postScript DecompileAll.java /tmp/proj/all.c
// 已在 Ghidra 12.2 headless 下验证（13 个函数全部反编译成功）。
import ghidra.app.decompiler.DecompInterface;
import ghidra.app.decompiler.DecompileResults;
import ghidra.app.script.GhidraScript;
import ghidra.program.model.listing.Function;
import ghidra.program.model.listing.FunctionIterator;

import java.io.PrintWriter;

public class DecompileAll extends GhidraScript {
    @Override
    public void run() throws Exception {
        String[] args = getScriptArgs();
        String outPath = (args.length > 0) ? args[0] : (System.getProperty("user.dir") + "/decompiled.c");

        PrintWriter out = new PrintWriter(outPath, "UTF-8");
        DecompInterface ifc = new DecompInterface();
        ifc.openProgram(currentProgram);

        int ok = 0, fail = 0;
        FunctionIterator it = currentProgram.getFunctionManager().getFunctions(true);
        while (it.hasNext() && !monitor.isCancelled()) {
            Function f = it.next();
            DecompileResults r = ifc.decompileFunction(f, 60, monitor);
            out.println("/* ==== " + f.getName() + " @ " + f.getEntryPoint() + " ==== */");
            if (r != null && r.decompileCompleted()) {
                out.println(r.getDecompiledFunction().getC());
                ok++;
            } else {
                out.println("/* DECOMPILE FAILED */");
                fail++;
            }
        }
        out.close();
        ifc.dispose();
        println("DecompileAll: " + ok + " ok, " + fail + " failed -> " + outPath);
    }
}