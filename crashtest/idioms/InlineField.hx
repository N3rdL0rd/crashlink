class InlineField {
    static inline function manhattan(p:Point):Int return p.x + p.y;
    static function main() {
        var p = new Point(3, 4);
        Sys.println(InlineField.manhattan(p));
        Sys.println(InlineField.manhattan(new Point(-1, 2)));
    }
}
class Point {
    public var x:Int; public var y:Int;
    public function new(a:Int, b:Int) { x = a; y = b; }
}
