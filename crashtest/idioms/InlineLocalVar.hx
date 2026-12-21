class InlineLocalVar {
    static inline function clamp(v:Int, lo:Int, hi:Int):Int {
        var t = v;
        if (t < lo) t = lo;
        if (t > hi) t = hi;
        return t;
    }
    static function main() {
        Sys.println(InlineLocalVar.clamp(5, 0, 3));
        Sys.println(InlineLocalVar.clamp(-2, 0, 3));
        Sys.println(InlineLocalVar.clamp(9, 0, 3));
    }
}
