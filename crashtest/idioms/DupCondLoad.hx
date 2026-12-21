class DupCondLoad {
    static function main() {
        var p = new DupCondLoadC(8);
        if (p.x > 0 && p.x < 100) Sys.println("in");
        if (p.x == p.x) Sys.println("eq");
    }
}
class DupCondLoadC {
    public var x:Int;
    public function new(v:Int) { x = v; }
}
