class IncdecStatic {
    static var s:Int = 0;
    static function main() {
        IncdecStatic.s++;
        Sys.println(IncdecStatic.s);
        IncdecStatic.s += 10;
        Sys.println(IncdecStatic.s--);
        Sys.println(IncdecStatic.s);
    }
}
