class GenericClass {
    static function main() {
        var b = new Box<Int>(5);
        Sys.println(b.get());
        var s = new Box<String>("hi");
        Sys.println(s.get());
    }
}
class Box<T> {
    var v:T;
    public function new(x:T) { v = x; }
    public function get():T return v;
}
