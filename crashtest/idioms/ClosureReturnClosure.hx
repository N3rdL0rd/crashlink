class ClosureReturnClosure {
    static function make():Int->(Void->Int) {
        return function(n:Int) {
            return function() return n * 3;
        };
    }
    static function main() {
        var mk = make();
        var f = mk(10);
        var g = mk(20);
        Sys.println(f());
        Sys.println(g());
    }
}
