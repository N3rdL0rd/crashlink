class InlineTwoSites {
    static inline function dbl(x:Int):Int return x * 2;
    static inline function scale(a:Int, b:Int):Int return dbl(a) * b + dbl(b);
    static function main() {
        Sys.println(InlineTwoSites.scale(3, 2));
        Sys.println(InlineTwoSites.scale(3, 2) + InlineTwoSites.scale(1, 4));
    }
}
