package com.shop.tool;

/** Run as a separate Java process by its test. */
public final class ReportTool {
    private ReportTool() {
    }

    public static void main(String[] args) {
        System.out.print(ReportFormat.line(args.length == 0 ? "none" : args[0]));
    }
}
