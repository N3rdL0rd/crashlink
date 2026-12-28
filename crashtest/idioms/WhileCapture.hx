class WhileCapture {
    var n:Int = 0;
    var f:Void->Int;
    public function new() {
        f = function() { n++; return n; };
    }
    public function step():Int return f();
    static function main() {
        var c = new WhileCapture();
        var i = 0;
        var acc = 0;
        while (i < 3) { i++; acc += c.step(); }
        Sys.println(acc);
        Sys.println(c.step());
    }
}
