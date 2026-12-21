class ArrayOfClosures {
    static function main() {
        var fs:Array<Void->Int> = [function() return 1, function() return 2, function() return 3];
        for (f in fs) Sys.println(f());
        fs.push(function() return 4);
        Sys.println(fs.length);
        var gs:Array<Int->Int> = [function(x:Int) return x * 2, function(x:Int) return x + 1];
        for (g in gs) Sys.println(g(5));
    }
}
