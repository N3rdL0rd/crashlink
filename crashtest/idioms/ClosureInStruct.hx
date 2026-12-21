typedef Ops = { apply:Int->Int, name:String }

class ClosureInStruct {
    static function main() {
        var s:Ops = { apply: function(x:Int) return x * x, name: "sq" };
        Sys.println(s.apply(7));
        Sys.println(s.name);
        s.apply = function(x:Int) return x + 1;
        Sys.println(s.apply(7));
    }
}
