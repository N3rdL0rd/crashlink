class UintArith {
    static function main() {
        var a:UInt = 0xFF00FF00;
        var b:UInt = 0x00FF00FF;
        Sys.println(a > b);
        Sys.println(a < b);
        var c = a >>> 16;
        Sys.println(c);
        var d:UInt = a + b;
        Sys.println(d > 0);
        var e:UInt = 255;
        Sys.println(e & 0xFF);
        Sys.println(e | 0x100);
    }
}
