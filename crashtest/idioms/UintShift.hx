class UintShift {
    static function main() {
        var x = 0xFF00FF;
        Sys.println((x >>> 8) & 255);
        Sys.println((x >>> 16) & 255);
        Sys.println(x & 0xFF);
        var y:Int = 0x123456;
        Sys.println(((y : UInt) >>> 4 : Int) & 255);
    }
}
