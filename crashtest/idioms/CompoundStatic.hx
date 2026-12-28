class CompoundStatic {
    static var v:Int = 0;
    static function main() {
        CompoundStatic.v = 20;
        CompoundStatic.v += 8;
        Sys.println(CompoundStatic.v);
        CompoundStatic.v *= 2;
        Sys.println(CompoundStatic.v);
    }
}
