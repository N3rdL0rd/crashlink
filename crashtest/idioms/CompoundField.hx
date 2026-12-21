class CompoundField {
    static function main() {
        var p = new CompoundFieldC();
        p.v = 10;
        p.v += 5;
        Sys.println(p.v);
        p.v *= 3;
        Sys.println(p.v);
        p.v -= 7;
        Sys.println(p.v);
    }
}
class CompoundFieldC {
    public var v:Int = 0;
    public function new() {}
}
