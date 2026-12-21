class DupFieldLoad {
    static function main() {
        var p = new DupFieldLoadC(3, 4);
        Sys.println(p.x + p.x);
        Sys.println(p.x * p.y + p.x);
    }
}
class DupFieldLoadC {
    public var x:Int; public var y:Int;
    public function new(a:Int, b:Int) { x = a; y = b; }
}
