class FloatIntMix {
    static function main() {
        var f = 3.7;
        Sys.println(Math.round(f));
        Sys.println(Math.floor(f));
        Sys.println(Math.ceil(f));
        Sys.println(Std.int(f));
        Sys.println(f > 3);
        var g = 2.0;
        Sys.println(Std.int(g));
    }
}
