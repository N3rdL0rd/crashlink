class StaticClosureArray {
    public static var fs:Array<Void->Int>;
    static function main() {
        StaticClosureArray.fs = [function() return 10, function() return 20];
        for (f in StaticClosureArray.fs) Sys.println(f());
    }
}
