class IntBitops {
    static function main() {
        var x = 0xA;
        Sys.println(x & 0xC);
        Sys.println(x | 0x5);
        Sys.println(x ^ 0xF);
        Sys.println(~x);
        Sys.println(x << 2);
        Sys.println(x >> 1);
        Sys.println(x >>> 1);
    }
}
