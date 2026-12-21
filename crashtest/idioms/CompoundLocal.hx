class CompoundLocal {
    static function main() {
        var x = 10;
        x += 5; Sys.println(x);
        x -= 3; Sys.println(x);
        x *= 2; Sys.println(x);
        x = Std.int(x / 4); Sys.println(x);
        x %= 5; Sys.println(x);
        var fl = 1.5;
        fl /= 0.5; Sys.println(fl);
        fl %= 1.0; Sys.println(fl);
    }
}
