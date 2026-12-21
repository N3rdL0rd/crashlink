class UintChannels {
    static function pack(r:Int, g:Int, b:Int):Int return ((r << 16) | (g << 8) | b) & 0xFFFFFF;
    static function r(c:Int):Int return (c >>> 16) & 255;
    static function g(c:Int):Int return (c >>> 8) & 255;
    static function b(c:Int):Int return c & 255;
    static function main() {
        var c = UintChannels.pack(200, 100, 50);
        Sys.println(UintChannels.r(c));
        Sys.println(UintChannels.g(c));
        Sys.println(UintChannels.b(c));
    }
}
