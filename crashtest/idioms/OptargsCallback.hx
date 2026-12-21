class OptargsCallback {
    static function f(?cb:Void->Int):Int return cb == null ? -1 : cb();
    static function main() {
        Sys.println(OptargsCallback.f());
        Sys.println(OptargsCallback.f(() -> 42));
    }
}
