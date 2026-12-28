class ClosureNested {
    static function make(a:Int):Int->(Int->Int) {
        return function(b:Int) return function(c:Int) return a + b * c;
    }
    static function main() {
        var f = make(2);
        var g = f(3);
        Sys.println(g(4));
        Sys.println(f(10)(20));
    }
}
