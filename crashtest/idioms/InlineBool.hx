class InlineBool {
    static inline function pos(x:Int):Bool return x > 0;
    static inline function neg(x:Int):Bool return x < 0;
    static function main() {
        Sys.println(InlineBool.pos(3));
        Sys.println(InlineBool.pos(-1));
        Sys.println(InlineBool.neg(-3));
        Sys.println(InlineBool.neg(3));
    }
}
