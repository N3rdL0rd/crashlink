class DynFuncMember {
    static function main() {
        var c = new DynFuncMemberC();
        c.f = function() return 11;
        Sys.println(c.f());
        c.g = function(x:Int) return x * 2;
        Sys.println(c.g(21));
    }
}
class DynFuncMemberC {
    public var f:Void->Int;
    public var g:Int->Int;
    public function new() {}
}
