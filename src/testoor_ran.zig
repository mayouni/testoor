//! Testoor core -- SELECTION BY WHAT EACH TOUR RAN (TESTOOR_PROTOCOL_3.md section 6.25).
//!
//! `testoor impact` without a logbook selects by the names a tour's text mentions: safe over a complete graph, and wide.
//! A run's logbook knows more: the functions each tour ran. A tour that ran none of the changed functions did, before the
//! change, exactly what it does after it, since nothing it executed is different; so it need not run again. That holds
//! only for a tour whose record is WHOLE: the watcher says that it watched all of it (`[testoor watched all]`), it ran to
//! its end, and its walks agreed. A tour whose record is not whole is selected at every change. In a unit written in
//! Haro, whose tests are read as Haro reads them and whose probe says nothing of what it watched, it keeps the rule of
//! the names, joined with its record. (Until 3.7 that was so for every language; the words of a Python test name neither
//! a constructor, `__init__`, nor what a fixture runs, so a test could be left out.)
//!
//! What a changed id obliges:
//!   some tour ran it                     the tours that ran it
//!   no tour ran it, and it is not new    none: no recorded tour can meet the change (`never_ran`)
//!   no tour ran it, and it is new        the tours that ran a function that can reach it by the graph: it may now be
//!                                        called where another function was. New: the diff adds its definition's line, or
//!                                        the caller named it (`--changed`) and nobody can say. `never_ran` names it too
//!   an id a tour ran that the graph no longer holds      the tours that ran it, whatever the diff shows (in Python a
//!                                        definition that a diff removes concerns every test: an import of it now fails)
//! A file's own statements, a line no node holds, and what the diff's reader says concerns every test
//! (testoor_diff.zig, `every`) select every tour.
//!
//! The record must be of the code the change starts from. The core cannot know that, and does not say it.

const std = @import("std");
const Allocator = std.mem.Allocator;
const G = @import("testoor_graph.zig");
const T = @import("testoor_text.zig");

/// one tour of the logbook: the ids it ran, whether its record is whole, and whether the names' rule selects it
pub const Tour = struct { file: []const u8, ran: []const []const u8, whole: bool, by_names: bool };

pub const Change = struct {
    changed: []const []const u8,
    /// the ids among them that may be new
    fresh: []const []const u8 = &.{},
    /// not empty: why every tour is concerned
    every: []const u8 = "",
    /// tours whose own file changed; tours whose file is gone; test files the logbook does not hold
    touched: []const []const u8 = &.{},
    gone: []const []const u8 = &.{},
    unrecorded: []const []const u8 = &.{},
};

pub const Chosen = struct {
    selected: []const []const u8,
    skipped: []const []const u8,
    never_ran: []const []const u8,
    whole: usize,
    every: []const u8,
};

fn has(fold: G.Fold, list: []const []const u8, x: []const u8) bool {
    for (list) |y| if (G.sameId(fold, x, y)) return true;
    return false;
}

fn isTopId(g: G.Graph, id: []const u8) bool {
    return if (g.indexOf(id)) |i| G.isTop(g.nodes[i]) else std.mem.startsWith(u8, id, "<top>");
}

fn isTestId(g: G.Graph, id: []const u8) bool {
    return if (g.indexOf(id)) |i| G.isTest(g.nodes[i]) else false;
}

pub fn select(a: Allocator, g: G.Graph, ch: Change, tours: []const Tour) !Chosen {
    var every = ch.every;
    var targets: std.StringHashMapUnmanaged(void) = .empty;
    const key = struct {
        fn of(al: Allocator, fold: G.Fold, s: []const u8) ![]const u8 {
            return if (fold == .ascii) T.lowerAscii(al, s) else s;
        }
    }.of;
    var recorded: std.StringHashMapUnmanaged(void) = .empty;
    for (tours) |t| for (t.ran) |id| try recorded.put(a, try key(a, g.fold, id), {});
    var never: std.ArrayList([]const u8) = .empty;
    var new_ids: std.ArrayList([]const u8) = .empty;
    for (ch.changed) |c| {
        if (isTopId(g, c)) {
            if (every.len == 0) every = try std.fmt.allocPrint(a, "{s}, a file's own statements, changed", .{c});
            continue;
        }
        const k = try key(a, g.fold, c);
        if (recorded.contains(k)) {
            try targets.put(a, k, {});
        } else if (has(g.fold, ch.fresh, c) and isTestId(g, c)) {
            // a new test: the tours that ran the other tests of its file; with none, its file is a tour nobody recorded
            const file = g.nodes[g.indexOf(c).?].file;
            var found = false;
            for (g.nodes) |n| {
                if (!G.isTest(n) or !std.mem.eql(u8, n.file, file)) continue;
                const kn = try key(a, g.fold, n.id);
                if (!recorded.contains(kn)) continue;
                found = true;
                try targets.put(a, kn, {});
            }
            if (!found and every.len == 0) every = try std.fmt.allocPrint(a, "{s} is a new test in a file that no recorded tour tests", .{c});
        } else if (has(g.fold, ch.fresh, c)) {
            try new_ids.append(a, c);
            try never.append(a, c); // no recorded tour ran it either, and the record says so
        } else try never.append(a, c);
    }
    // the new functions, all at once: what can reach one of them, an open node among it
    if (new_ids.items.len > 0) {
        const first = new_ids.items[0];
        for (g.nodes) |n| if (n.open) try new_ids.append(a, n.id);
        for (try G.reach(a, g, new_ids.items)) |id| {
            if (isTopId(g, id)) {
                if (every.len == 0) every = try std.fmt.allocPrint(a, "{s} is new, and a file's own statements reach it or another new one", .{first});
            } else try targets.put(a, try key(a, g.fold, id), {});
        }
    }
    var sel: std.ArrayList([]const u8) = .empty;
    var skip: std.ArrayList([]const u8) = .empty;
    var whole: usize = 0;
    for (tours) |t| {
        if (has(.none, ch.gone, t.file)) continue;
        if (t.whole) whole += 1;
        var hit = every.len > 0 or has(.none, ch.touched, t.file) or (!t.whole and (t.by_names or !std.mem.eql(u8, g.language, "haro")));
        for (t.ran) |id| {
            if (hit) break;
            hit = targets.contains(try key(a, g.fold, id)) or g.indexOf(id) == null;
        }
        if (hit) try sel.append(a, t.file) else try skip.append(a, t.file);
    }
    for (ch.unrecorded) |f| if (!has(.none, sel.items, f)) try sel.append(a, f);
    return .{ .selected = sel.items, .skipped = skip.items, .never_ran = never.items, .whole = whole, .every = every };
}

// ── tests ────────────────────────────────────────────────────

const testing = std.testing;
const J = @import("testoor_json.zig");

fn graphOf(a: Allocator) !G.Graph {
    return G.fromValue(a, try J.parse(a,
        \\{"complete":true,"language":"python","fold":"none","nodes":[
        \\{"id":"m.a","name":"a","kind":"method","file":"m.py","line":1},{"id":"m.b","name":"b","kind":"method","file":"m.py","line":5},
        \\{"id":"m.c","name":"c","kind":"method","file":"m.py","line":9},{"id":"m.n","name":"n","kind":"method","file":"m.py","line":12},
        \\{"id":"m.r","name":"r","kind":"method","file":"m.py","line":15},
        \\{"id":"<top>:m.py","name":"<top>","kind":"top","file":"m.py","line":0}],
        \\"edges":[{"from":"m.a","to":"m.b"},{"from":"m.c","to":"m.n"},{"from":"<top>:m.py","to":"m.r"}],"files":["m.py"]}
    ));
}

fn expectSel(want: []const []const u8, got: []const []const u8) !void {
    try testing.expectEqual(want.len, got.len);
    for (want, got) |w, x| try testing.expectEqualStrings(w, x);
}

test "BY WHAT EACH TOUR RAN: a tour that ran no changed function is skipped, whatever its text names" {
    var arena = std.heap.ArenaAllocator.init(testing.allocator);
    defer arena.deinit();
    const a = arena.allocator();
    const g = try graphOf(a);
    const tours = [_]Tour{
        .{ .file = "ab", .ran = &.{ "m.a", "m.b" }, .whole = true, .by_names = false },
        .{ .file = "a", .ran = &.{"m.a"}, .whole = true, .by_names = true },
        .{ .file = "c", .ran = &.{"m.c"}, .whole = true, .by_names = false },
    };
    // b changed: the tour that names its caller and took another way through it is skipped
    var r = try select(a, g, .{ .changed = &.{"m.b"} }, &tours);
    try expectSel(&.{"ab"}, r.selected);
    try expectSel(&.{ "a", "c" }, r.skipped);
    // n changed, nobody ran it, it is not new: no tour can meet it
    r = try select(a, g, .{ .changed = &.{"m.n"} }, &tours);
    try expectSel(&.{}, r.selected);
    try expectSel(&.{"m.n"}, r.never_ran);
    // n is new: the tours that ran its caller
    r = try select(a, g, .{ .changed = &.{"m.n"}, .fresh = &.{"m.n"} }, &tours);
    try expectSel(&.{"c"}, r.selected);
    // it is still a function that no tour ran, and the record says so
    try expectSel(&.{"m.n"}, r.never_ran);
    // new and reached by a file's own statements, or those statements changed: every tour
    r = try select(a, g, .{ .changed = &.{"m.r"}, .fresh = &.{"m.r"} }, &tours);
    try testing.expectEqual(@as(usize, 3), r.selected.len);
    r = try select(a, g, .{ .changed = &.{"<top>:m.py"} }, &tours);
    try testing.expectEqual(@as(usize, 3), r.selected.len);
}

test "A RECORD THAT IS NOT WHOLE is no reason to skip a tour; in Haro it keeps the names' rule, joined with what it holds" {
    var arena = std.heap.ArenaAllocator.init(testing.allocator);
    defer arena.deinit();
    const a = arena.allocator();
    const g = try graphOf(a);
    const tours = [_]Tour{
        .{ .file = "named", .ran = &.{}, .whole = false, .by_names = true },
        .{ .file = "ran", .ran = &.{"m.b"}, .whole = false, .by_names = false },
        .{ .file = "neither", .ran = &.{"m.c"}, .whole = false, .by_names = false },
    };
    var h = g;
    h.language = "haro";
    try testing.expectEqual(@as(usize, 3), (try select(a, g, .{ .changed = &.{"m.b"} }, &tours)).selected.len);
    const r = try select(a, h, .{ .changed = &.{"m.b"} }, &tours);
    try expectSel(&.{ "named", "ran" }, r.selected);
    try testing.expectEqual(@as(usize, 0), r.whole);
}

test "a function that is gone selects the tours that ran it; a changed, a deleted and a new test file are placed" {
    var arena = std.heap.ArenaAllocator.init(testing.allocator);
    defer arena.deinit();
    const a = arena.allocator();
    const g = try graphOf(a);
    const tours = [_]Tour{
        .{ .file = "old", .ran = &.{"m.gone"}, .whole = true, .by_names = false },
        .{ .file = "edited", .ran = &.{"m.c"}, .whole = true, .by_names = false },
        .{ .file = "deleted", .ran = &.{"m.gone"}, .whole = true, .by_names = false },
        .{ .file = "still", .ran = &.{"m.c"}, .whole = true, .by_names = false },
    };
    const r = try select(a, g, .{ .changed = &.{}, .touched = &.{"edited"}, .gone = &.{"deleted"}, .unrecorded = &.{"new"} }, &tours);
    try expectSel(&.{ "old", "edited", "new" }, r.selected);
    try expectSel(&.{"still"}, r.skipped);
}
