class PrivateClass {
    static function main() {
        var p = new PrivateImpl(4);
        Sys.println(p.get());
    }
}
private class PrivateImpl {
    var v:Int;
    public function new(x:Int) { v = x; }
    public function get():Int return v * 2;
}
