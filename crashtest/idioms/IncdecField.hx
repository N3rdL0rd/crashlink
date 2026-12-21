class IncdecField {
    static function main() {
        var p = new C();
        p.f++;
        Sys.println(p.f);
        ++p.f;
        Sys.println(p.f);
        p.f--;
        Sys.println(p.f);
    }
}
class C {
    public var f:Int = 0;
    public function new() {}
}
