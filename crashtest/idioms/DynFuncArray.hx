class DynFuncArray {
    static function main() {
        var fs:Array<Void->Int> = [function() return 1, function() return 2];
        for (f in fs) Sys.println(f());
        fs.push(function() return 3);
        Sys.println(fs.length);
    }
}
