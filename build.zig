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

    // the release: the program for every platform below, ReleaseSafe and stripped, each in
    // zig-out/release/<arch>-<os>/; tools/release.sh packs them with README.md, LICENSE and SHA256SUMS
    const release_step = b.step("release", "Build the program for every release platform into zig-out/release/");
    for (release_targets) |q| {
        const rel_mod = b.createModule(.{
            .root_source_file = b.path("src/testoor_main.zig"),
            .target = b.resolveTargetQuery(q),
            .optimize = .ReleaseSafe,
            .link_libc = true,
            .strip = true,
        });
        const rel_exe = b.addExecutable(.{ .name = "testoor", .root_module = rel_mod });
        const dir = b.fmt("release/{s}-{s}", .{ @tagName(q.cpu_arch.?), @tagName(q.os_tag.?) });
        const rel_install = b.addInstallArtifact(rel_exe, .{
            .dest_dir = .{ .override = .{ .custom = dir } },
            .pdb_dir = .disabled,
            .implib_dir = .disabled,
        });
        release_step.dependOn(&rel_install.step);
    }
}

/// The version of a release, the same as the first word after `testoor` in `testoor version`.
pub const version = "3.5.0";

const release_targets = [_]std.Target.Query{
    .{ .cpu_arch = .x86_64, .os_tag = .windows },
    .{ .cpu_arch = .x86_64, .os_tag = .linux, .abi = .musl },
    .{ .cpu_arch = .aarch64, .os_tag = .linux, .abi = .musl },
    .{ .cpu_arch = .x86_64, .os_tag = .macos },
    .{ .cpu_arch = .aarch64, .os_tag = .macos },
};
