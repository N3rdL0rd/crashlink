typedef Opts = { ?name:String, ?v:Int }

class StructOptional {
    static function main() {
        var o:Opts = {};
        Sys.println(o.name == null);
        o.name = "n"; o.v = 3;
        Sys.println(o.name + " " + o.v);
        var p:Opts = { name: "x" };
        Sys.println(p.name);
    }
}
