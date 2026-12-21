class CompoundBitwise {
    static function main() {
        var x = 12;
        x |= 3;
        Sys.println(x);
        x &= 10;
        Sys.println(x);
        x ^= 6;
        Sys.println(x);
        x <<= 2;
        Sys.println(x);
        x >>= 1;
        Sys.println(x);
    }
}
