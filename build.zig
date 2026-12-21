//! Testoor's build. `zig build` writes the program to zig-out/bin/testoor; `zig build test` runs the core's
//! tests, the golden cases included (each case under golden/ is judged byte for byte).
//! Zig 0.15.2. The core links nothing but the C library.

const std = @import("std");

pub fn build(b: *std.Build) void {
    const target = b.standardTargetOptions(.{});
    const optimize = b.standardOptimizeOption(.{});

    // the program: one native executable that any language's tests can talk to
    const exe_mod = b.createModule(.{
        .root_source_file = b.path("src/testoor_main.zig"),
        .target = target,
        .optimize = optimize,
        .link_libc = true,
    });
    const exe = b.addExecutable(.{ .name = "testoor", .root_module = exe_mod });
    const install = b.addInstallArtifact(exe, .{});
    b.getInstallStep().dependOn(&install.step);
    const exe_step = b.step("testoor-exe", "Build the program: zig-out/bin/testoor (the same as `zig build`)");
    exe_step.dependOn(&install.step);

    // the core's tests: run from this folder, with the golden cases found through TESTOOR_GOLDEN
    const test_mod = b.createModule(.{
        .root_source_file = b.path("src/testoor.zig"),
        .target = target,
        .optimize = optimize,
        .link_libc = true,
    });
    const tests = b.addTest(.{ .root_module = test_mod });
    const run = b.addRunArtifact(tests);
    run.setCwd(b.path("."));
    run.setEnvironmentVariable("TESTOOR_GOLDEN", b.pathFromRoot("golden"));
    const test_step = b.step("test", "Test the core: the judge, the logbook, the graph, and every golden case byte for byte");
    test_step.dependOn(&run.step);
}
