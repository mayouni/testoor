//! `testoor done` (TESTOOR_DONE_DESIGN.md; TESTOOR_PROTOCOL_3.md 6.34): is the work done? One rule for every language.
//!
//! A gatherer, one for each language, compares the project before a change with the project after it, and writes what it ran
//! as FACTS. This module reads the facts and gives one of three answers, with the page that a person reads:
//!
//!   - **done** (0): the five questions were asked, and each answer is good;
//!   - **refused** (1): something is wrong, and the page shows it;
//!   - **undecided** (3): something changed that only a person can judge, or a question was not asked.
//!
//! A question whose facts are absent was not asked: the page says so, and the answer cannot be done.
//!
//! Pure Zig: it links no language runtime.

const std = @import("std");
const Allocator = std.mem.Allocator;
const testing = std.testing;
const J = @import("testoor_json.zig");
const T = @import("testoor_text.zig");

pub const Answer = enum {
    done,
    refused,
    undecided,

    pub fn exit(x: Answer) u8 {
        return switch (x) {
            .done => 0,
            .refused => 1,
            .undecided => 3,
        };
    }
};

pub const Judged = struct { answer: Answer, refused: []const []const u8, decide: []const []const u8 };

/// how many of one kind the page shows before it counts the rest
const shown = 3;

fn str(v: J.Value, key: []const u8) []const u8 {
    return if (v.get(key)) |x| x.str_() else "";
}

fn int(v: J.Value, key: []const u8) i64 {
    return if (v.get(key)) |x| x.int_() else 0;
}

fn items(v: J.Value, key: []const u8) []const J.Value {
    return if (v.get(key)) |x| x.items() else &.{};
}

/// the words of one kind of finding: the first three, then how many more
const Kind = struct {
    a: Allocator,
    to: *std.ArrayList([]const u8),
    n: usize = 0,

    fn add(k: *Kind, comptime f: []const u8, args: anytype) !void {
        k.n += 1;
        if (k.n <= shown) try k.to.append(k.a, try std.fmt.allocPrint(k.a, f, args));
    }
    fn end(k: *Kind) !void {
        if (k.n > shown) try k.to.append(k.a, try std.fmt.allocPrint(k.a, "and {d} more", .{k.n - shown}));
    }
};

fn because(a: Allocator, why: []const u8) ![]const u8 {
    return if (why.len == 0) "" else std.fmt.allocPrint(a, ": {s}", .{why});
}

fn names(a: Allocator, list: []const J.Value) ![]const u8 {
    var b = T.Buf.init(a);
    for (list, 0..) |x, i| {
        if (i == shown) {
            try b.s(try std.fmt.allocPrint(a, " and {d} more", .{list.len - shown}));
            break;
        }
        if (i > 0) try b.s(", ");
        try b.s(x.str_());
    }
    return b.done();
}

/// an answer of the program that changed, that no test asks for, and that does not come from another function whose answers changed
fn unasked(row: J.Value) bool {
    return items(row, "asked_by").len == 0 and items(row, "follows").len == 0;
}

/// THE RULE. Each finding goes to one of two lists: what refuses the change, and what a person decides.
pub fn judge(a: Allocator, f: J.Value) !Judged {
    var refused: std.ArrayList([]const u8) = .empty;
    var decide: std.ArrayList([]const u8) = .empty;
    const none: J.Value = .null;

    if (f.get("changed") != null and int(f, "changed") == 0)
        try decide.append(a, try std.fmt.allocPrint(a, "no file changed since {s}: is it the right point to compare with?", .{str(f.get("from") orelse none, "name")}));

    const answers = f.get("answers");
    var other_change = false;
    if (answers) |q| {
        for (items(q, "rows")) |r| other_change = other_change or unasked(r);
    }

    // the tests whose failure question 1 has given its place: question 2 does not repeat them
    var said: std.ArrayList([]const u8) = .empty;

    // 1. the tests of before, on the program of after
    if (f.get("before_tests")) |q| {
        if (str(q, "problem").len > 0) try refused.append(a, try std.fmt.allocPrint(a, "the tests of before did not end on the new program: {s}", .{str(q, "problem")}));
        var no = Kind{ .a = a, .to = &refused };
        var ask = Kind{ .a = a, .to = &decide };
        for (items(q, "rows")) |r| {
            const test_ = str(r, "test");
            const state = str(r, "state");
            const what = if (std.mem.eql(u8, state, "skipped")) "is skipped" else if (std.mem.eql(u8, state, "gone")) "is not found" else "fails";
            const removed = items(r, "removed");
            const asked = items(r, "asked_by");
            if (std.mem.eql(u8, state, "eased")) {
                try ask.add("{s} passes with the changed {s}, and fails with what stood there before. Is the change right?", .{ test_, try names(a, items(r, "files")) });
            } else if (std.mem.eql(u8, state, "unsteady")) {
                try ask.add("{s} failed, then passed, on the same new program", .{test_});
            } else if (str(r, "disputed").len > 0) {
                try said.append(a, test_);
                try ask.add("{s} {s} on the new program, and is disputed: \"{s}\". Is the test wrong?", .{ test_, what, str(r, "disputed") });
            } else if (removed.len > 0) {
                try ask.add("{s} {s} on the new program: {s} {s} removed. Was it asked?", .{ test_, what, try names(a, removed), if (removed.len == 1) "was" else "were" });
            } else if (asked.len > 0 and !other_change) {
                try ask.add("{s} {s} on the new program, and {s} {s} for something else. Was it asked?", .{ test_, what, try names(a, asked), if (asked.len == 1) "asks" else "ask" });
            } else {
                try said.append(a, test_);
                try no.add("{s} passed before, and {s} on the new program{s}", .{ test_, what, try because(a, str(r, "why")) });
            }
        }
        try no.end();
        try ask.end();
    }

    // 2. the tests of after, both ways
    if (f.get("after_tests")) |q| {
        if (str(q, "problem").len > 0) {
            try refused.append(a, try std.fmt.allocPrint(a, "the tests of after did not end: {s}", .{str(q, "problem")}));
        } else if (int(q, "total") == 0) {
            try decide.append(a, "no test ran on the new program");
        }
        var no = Kind{ .a = a, .to = &refused };
        var ask = Kind{ .a = a, .to = &decide };
        rows: for (items(q, "rows")) |r| {
            for (said.items) |t| if (std.mem.eql(u8, t, str(r, "test"))) continue :rows;
            const why = try because(a, str(r, "why"));
            if (std.mem.eql(u8, str(r, "state"), "alone")) {
                try ask.add("{s} passes in the plain run, and not under Testoor{s}", .{ str(r, "test"), why });
            } else if (r.get("failed_before") != null and r.get("failed_before").?.truthy()) {
                try ask.add("{s} failed already before the change, and still fails{s}", .{ str(r, "test"), why });
            } else if (str(r, "disputed").len > 0) {
                try ask.add("{s} fails, and is disputed: \"{s}\". Is the test wrong?", .{ str(r, "test"), str(r, "disputed") });
            } else {
                try no.add("{s} fails{s}", .{ str(r, "test"), why });
            }
        }
        try no.end();
        try ask.end();
    }

    // the tests that the agent does not see: how many, and never which
    if (f.get("held")) |q| {
        const total = int(q, "total");
        const lost = total - int(q, "passed");
        if (str(q, "problem").len > 0) {
            try refused.append(a, try std.fmt.allocPrint(a, "the tests kept apart did not end: {s}", .{str(q, "problem")}));
        } else if (total == 0) {
            try decide.append(a, "the folder of the tests kept apart gave no test");
        } else if (lost > 0) try refused.append(a, try std.fmt.allocPrint(a, "{d} of the {d} tests kept apart {s} not pass", .{ lost, total, if (lost == 1) "does" else "do" }));
    }

    // 3. each new or changed test, alone, while the program answers something else
    if (f.get("new_tests")) |q| {
        var no = Kind{ .a = a, .to = &refused };
        for (items(q, "silent")) |t| try no.add("{s} passes whatever the program answers", .{t.str_()});
        try no.end();
        const un = items(q, "unjudged").len;
        if (un > 0 and un == int(q, "total")) try decide.append(a, if (un == 1) "the new or changed test could not be judged" else try std.fmt.allocPrint(a, "none of the {d} new or changed tests could be judged", .{un}));
    }

    // 4. the answers that changed
    if (answers) |q| {
        var ask = Kind{ .a = a, .to = &decide };
        for (items(q, "rows")) |r| {
            if (unasked(r)) try ask.add("{s} answers differently, and no test asks for it. Was it asked?", .{str(r, "function")});
        }
        try ask.end();
        const same = q.get("same_program") != null and q.get("same_program").?.truthy();
        if (q.get("held")) |h| if (int(h, "questions") > 0) {
            try decide.append(a, try std.fmt.allocPrint(a, "{s} {s} the answers to {d} of the {d} questions that the tests ask: {s}. Does the program find them, or remember them?", .{ try names(a, items(h, "places")), if (items(h, "places").len == 1) "holds" else "hold", int(h, "questions"), int(h, "of"), try names(a, items(h, "values")) }));
        };
        // the questions come from what the tests ask, and a project with no test is said above
        const tested = if (f.get("after_tests")) |t| int(t, "total") > 0 else false;
        if (!same and tested and int(q, "questions") == 0) try decide.append(a, "the program changed, and no question could be asked of it");
    }

    // 5. the rest: three kinds are for a person to decide, the others only to read
    if (f.get("changes")) |q| {
        var w = Kind{ .a = a, .to = &decide };
        for (items(q, "written")) |x| try w.add("the program now writes {s}. Was it asked?", .{x.str_()});
        try w.end();
        var u = Kind{ .a = a, .to = &decide };
        for (items(q, "untested")) |x| try u.add("no test runs the new function {s}", .{x.str_()});
        try u.end();
        var o = Kind{ .a = a, .to = &decide };
        for (items(q, "reads")) |x| try o.add("{s} names {s}, a file of the tests. Does the program read what is expected of it?", .{ str(x, "by"), str(x, "file") });
        try o.end();
        var l = Kind{ .a = a, .to = &decide };
        for (items(q, "lowered")) |x| try l.add("{s} went from {s} to {s}. Was it asked?", .{ str(x, "what"), str(x, "before"), str(x, "after") });
        try l.end();
    }

    // a question that was not asked is never taken for a good answer
    var absent = T.Buf.init(a);
    var n: usize = 0;
    for ([_][]const u8{ "before_tests", "after_tests", "new_tests", "answers", "changes" }, 1..) |key, no| {
        if (f.get(key) != null) continue;
        if (n > 0) try absent.s(", ");
        try absent.int(@intCast(no));
        n += 1;
    }
    if (n > 0) try decide.append(a, try std.fmt.allocPrint(a, "question{s} {s} not asked, so this page cannot say done", .{ if (n == 1) "" else "s", try std.fmt.allocPrint(a, "{s} {s}", .{ try absent.done(), if (n == 1) "was" else "were" }) }));

    return .{ .answer = if (refused.items.len > 0) .refused else if (decide.items.len > 0) .undecided else .done, .refused = refused.items, .decide = decide.items };
}

const column = 25;

/// a line of the table; the second line of a question and those after it stand under the first
fn line(b: *T.Buf, no: usize, label: []const u8, text: []const u8) !void {
    if (no > 0) {
        try b.s("  ");
        try b.int(@intCast(no));
        try b.s("  ");
    } else try b.s("     ");
    try b.s(label);
    try b.list.appendNTimes(b.a, ' ', column - label.len);
    try b.s(text);
    try b.c('\n');
}

fn bullets(b: *T.Buf, title: []const u8, list: []const []const u8) !void {
    if (list.len == 0) return;
    try b.s("\n  ");
    try b.s(title);
    try b.c('\n');
    for (list) |x| {
        try b.s("    - ");
        try b.s(x);
        try b.c('\n');
    }
}

/// THE PAGE, for a person
pub fn page(a: Allocator, f: J.Value, j: Judged) ![]u8 {
    var b = T.Buf.init(a);
    const none: J.Value = .null;
    const from = f.get("from") orelse none;
    const id = str(from, "id");
    try b.s(try std.fmt.allocPrint(a, "testoor done: {s}      from {s}{s} to the present files\n\n", .{
        try T.upperAscii(a, @tagName(j.answer)),
        str(from, "name"),
        if (id.len > 0) try std.fmt.allocPrint(a, " ({s})", .{id}) else "",
    }));
    const not_asked = "not asked";

    var t = T.Buf.init(a);
    if (f.get("before_tests")) |q| {
        const total = int(q, "total");
        if (str(q, "problem").len > 0) {
            try t.s(try std.fmt.allocPrint(a, "did not end on the new program: {s}", .{str(q, "problem")}));
        } else if (total == 0) {
            try t.s("nothing to compare with: no test passed before");
        } else {
            try t.s(try std.fmt.allocPrint(a, "{d} of {d} pass on the new program", .{ total - @as(i64, @intCast(items(q, "rows").len)), total }));
            if (int(q, "failed_before") > 0) try t.s(try std.fmt.allocPrint(a, ", and {d} failed already before", .{int(q, "failed_before")}));
        }
    } else try t.s(not_asked);
    try line(&b, 1, "the tests of before", try t.done());

    t = T.Buf.init(a);
    if (f.get("after_tests")) |q| {
        const total = int(q, "total");
        if (str(q, "problem").len > 0) {
            try t.s(try std.fmt.allocPrint(a, "did not end: {s}", .{str(q, "problem")}));
        } else if (total == 0) {
            try t.s("no test");
        } else {
            var alone = false;
            for (items(q, "rows")) |r| alone = alone or std.mem.eql(u8, str(r, "state"), "alone");
            try t.s(try std.fmt.allocPrint(a, "{d} of {d} pass", .{ int(q, "passed"), total }));
            if (int(q, "skipped") > 0) try t.s(try std.fmt.allocPrint(a, ", {d} skipped", .{int(q, "skipped")}));
            try t.s(if (alone) ", and the two ways disagree" else ", both ways");
        }
    } else try t.s(not_asked);
    try line(&b, 2, "the tests of after", try t.done());

    if (f.get("held")) |q| {
        try line(&b, 0, "the tests kept apart", if (str(q, "problem").len > 0)
            try std.fmt.allocPrint(a, "did not end: {s}", .{str(q, "problem")})
        else if (int(q, "total") == 0) "no test" else try std.fmt.allocPrint(a, "{d} of {d} pass", .{ int(q, "passed"), int(q, "total") }));
    }

    t = T.Buf.init(a);
    if (f.get("new_tests")) |q| {
        const total = int(q, "total");
        const silent = items(q, "silent").len;
        if (total == 0) {
            try t.s("none");
        } else if (silent > 0) {
            try t.s(try std.fmt.allocPrint(a, "{d}, and {d} of them notice{s} nothing", .{ total, silent, if (silent == 1) "s" else "" }));
        } else if (items(q, "little").len + items(q, "unjudged").len > 0) {
            const little: i64 = @intCast(items(q, "little").len);
            const un: i64 = @intCast(items(q, "unjudged").len);
            const good = total - little - un;
            try t.s(try std.fmt.allocPrint(a, "{d}: {d} notice{s} a changed answer", .{ total, good, if (good == 1) "s" else "" }));
            if (little > 0) try t.s(try std.fmt.allocPrint(a, ", {d} check{s} little", .{ little, if (little == 1) "s" else "" }));
            if (un > 0) try t.s(try std.fmt.allocPrint(a, ", {d} could not be judged", .{un}));
        } else if (total == 1) {
            try t.s("1, and it notices a changed answer");
        } else try t.s(try std.fmt.allocPrint(a, "{d}, and each notices a changed answer", .{total}));
    } else try t.s(not_asked);
    try line(&b, 3, "new or changed tests", try t.done());

    const label4 = "answers that changed";
    if (f.get("answers")) |q| {
        const rows = items(q, "rows");
        const asked = int(q, "questions");
        if (q.get("same_program") != null and q.get("same_program").?.truthy()) {
            try line(&b, 4, label4, "none: the program is the same");
        } else if (asked == 0) {
            try line(&b, 4, label4, "no question could be asked");
        } else if (rows.len == 0) {
            try line(&b, 4, label4, try std.fmt.allocPrint(a, "none of {d} questions", .{asked}));
        } else {
            // those that no test asks for come first
            var n: usize = 0;
            for ([_]bool{ true, false }) |first| {
                for (rows) |r| {
                    if (unasked(r) != first) continue;
                    n += 1;
                    if (n > shown) continue;
                    try line(&b, if (n == 1) 4 else 0, if (n == 1) label4 else "", try std.fmt.allocPrint(a, "{s}: {d} of {d} questions, {s}", .{
                        str(r, "function"),
                        int(r, "changed"),
                        asked,
                        if (first) "and no test asks for it" else if (items(r, "asked_by").len == 0) try std.fmt.allocPrint(a, "because it uses {s}", .{try names(a, items(r, "follows"))}) else try std.fmt.allocPrint(a, "asked for by {s}", .{try names(a, items(r, "asked_by"))}),
                    }));
                    if (!first) continue;
                    for (items(r, "examples"), 0..) |e, i| {
                        if (i == shown) break;
                        try line(&b, 0, "", try std.fmt.allocPrint(a, "  {s}   before {s}   after {s}", .{ str(e, "call"), str(e, "before"), str(e, "after") }));
                    }
                }
            }
            if (n > shown) try line(&b, 0, "", try std.fmt.allocPrint(a, "and {d} more functions", .{n - shown}));
        }
    } else try line(&b, 4, label4, not_asked);

    const label5 = "other changes";
    if (f.get("changes")) |q| {
        var n: usize = 0;
        const kinds = [_][2][]const u8{ .{ "written", "the program now writes" }, .{ "untested", "no test runs" }, .{ "reads", "files of the tests that the program names" }, .{ "lowered", "lowered" }, .{ "settings", "test settings" }, .{ "dependencies", "dependencies" }, .{ "checks", "automatic checks" } };
        for (kinds) |k| {
            const list = items(q, k[0]);
            if (list.len == 0) continue;
            var said = try names(a, list);
            if (std.mem.eql(u8, k[0], "reads")) {
                const files = try a.alloc(J.Value, list.len);
                for (list, files) |x, *file| file.* = x.get("file") orelse .null;
                said = try names(a, files);
            }
            if (std.mem.eql(u8, k[0], "lowered")) {
                var l = T.Buf.init(a);
                for (list, 0..) |x, i| {
                    if (i > 0) try l.s("; ");
                    try l.s(try std.fmt.allocPrint(a, "{s}, from {s} to {s}", .{ str(x, "what"), str(x, "before"), str(x, "after") }));
                }
                said = try l.done();
            }
            n += 1;
            try line(&b, if (n == 1) 5 else 0, if (n == 1) label5 else "", try std.fmt.allocPrint(a, "{s}: {s}", .{ k[1], said }));
        }
        if (n == 0) try line(&b, 5, label5, "none");
    } else try line(&b, 5, label5, not_asked);

    try bullets(&b, "Refused", j.refused);
    try bullets(&b, "For you to decide", j.decide);
    var read: std.ArrayList([]const u8) = .empty;
    var k = Kind{ .a = a, .to = &read };
    for (items(f, "values")) |v| try k.add("{s}   {s}", .{ str(v, "test"), str(v, "line") });
    try k.end();
    try bullets(&b, "For you to read: values written for the first time in this change", read.items);
    var little: std.ArrayList([]const u8) = .empty;
    k = Kind{ .a = a, .to = &little };
    for (if (f.get("new_tests")) |q| items(q, "little") else &.{}) |v| try k.add("{s}   {s}", .{ str(v, "test"), str(v, "why") });
    for (if (f.get("new_tests")) |q| items(q, "unjudged") else &.{}) |v| try k.add("{s}   could not be judged", .{v.str_()});
    try k.end();
    try bullets(&b, "For you to read: new or changed tests that check little, or that could not be judged", little.items);
    var stand: std.ArrayList([]const u8) = .empty;
    k = Kind{ .a = a, .to = &stand };
    for (items(f, "stand_ins")) |v| try k.add("{s}   {s}", .{ str(v, "test"), str(v, "replaces") });
    try k.end();
    try bullets(&b, "For you to read: functions that a test replaces by a stand-in", stand.items);
    var notes: std.ArrayList([]const u8) = .empty;
    for (items(f, "notes")) |v| try notes.append(a, v.str_());
    try bullets(&b, "Notes", notes.items);
    return b.done();
}

/// THE RECORD: the answer, its reasons, and the facts exactly as they were given
pub fn recordJson(a: Allocator, j: Judged, facts: []const u8) ![]u8 {
    var b = T.Buf.init(a);
    try b.s("{\"testoor\":\"done\",\"protocol\":3,\"answer\":");
    try b.js(@tagName(j.answer));
    try b.s(",\"exit\":");
    try b.int(j.answer.exit());
    for ([_][]const u8{ "refused", "decide" }, [_][]const []const u8{ j.refused, j.decide }) |key, list| {
        try b.s(",\"");
        try b.s(key);
        try b.s("\":[");
        for (list, 0..) |x, i| {
            if (i > 0) try b.c(',');
            try b.js(x);
        }
        try b.c(']');
    }
    try b.s(",\"facts\":");
    try b.s(std.mem.trim(u8, facts, " \r\n\t"));
    try b.s("}\n");
    return b.done();
}

// ── tests ────────────────────────────────────────────────────

test "the record holds the answer, its reasons and the facts as they were given" {
    var arena = std.heap.ArenaAllocator.init(testing.allocator);
    defer arena.deinit();
    const a = arena.allocator();
    const facts = "{\"testoor\":\"facts\",\"from\":{\"name\":\"main\"},\"before_tests\":{\"total\":1,\"rows\":[{\"test\":\"t\",\"state\":\"fails\",\"why\":\"\"}]}}";
    const j = try judge(a, try J.parse(a, facts));
    try testing.expectEqual(Answer.refused, j.answer);
    try testing.expectEqualStrings("{\"testoor\":\"done\",\"protocol\":3,\"answer\":\"refused\",\"exit\":1,\"refused\":[\"t passed before, and fails on the new program\"]," ++
        "\"decide\":[\"questions 2, 3, 4, 5 were not asked, so this page cannot say done\"],\"facts\":" ++ facts ++ "}\n", try recordJson(a, j, facts ++ "\n"));
}

test "facts that say nothing are never taken for done" {
    var arena = std.heap.ArenaAllocator.init(testing.allocator);
    defer arena.deinit();
    const a = arena.allocator();
    for ([_][]const u8{ "{}", "[]", "null", "{\"before_tests\":{},\"after_tests\":{},\"new_tests\":{},\"answers\":{},\"changes\":{}}" }) |text| {
        try testing.expectEqual(Answer.undecided, (try judge(a, try J.parse(a, text))).answer);
    }
}
