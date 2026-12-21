class DynFuncNullCheck {
    static function main() {
        var c = new DynFuncNullCheckC();
        if (c.f != null) Sys.println(c.f());
        c.f = function() return 3;
        Sys.println(c.f());
    }
}
class DynFuncNullCheckC {
    public var f:Void->Int;
    public function new() {}
}
