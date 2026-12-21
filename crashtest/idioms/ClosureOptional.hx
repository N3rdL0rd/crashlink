class ClosureOptional {
    static function make(k:Int):(?Int)->Int {
        return function(?x:Int) return (x == null ? k : x) * 2;
    }
    static function main() {
        var f = ClosureOptional.make(4);
        Sys.println(f(2));
        Sys.println(f());
    }
}
