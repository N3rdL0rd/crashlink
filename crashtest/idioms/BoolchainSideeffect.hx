class BoolchainSideeffect {
    static var log:Array<String> = [];
    static function mark(s:String):Bool { log.push(s); return true; }
    static function f():Bool {
        return mark("a") && mark("b") || mark("c");
    }
    static function main() {
        var log = BoolchainSideeffect.log;
        Sys.println(BoolchainSideeffect.f());
        Sys.println(BoolchainSideeffect.log);
    }
}
