typedef S = { ?f:Void->Int, name:String }

class DynFuncStruct {
    static function main() {
        var s:S = { name: "x" };
        if (s.f == null) Sys.println("none");
        s.f = function() return 9;
        Sys.println(s.f());
        Sys.println(s.name);
    }
}
