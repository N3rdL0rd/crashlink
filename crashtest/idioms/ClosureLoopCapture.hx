class ClosureLoopCapture {
    static function make(x:Int):Void->Int return function() return x * 10;
    static function main() {
        for (i in 0...3) {
            var f = ClosureLoopCapture.make(i);
            Sys.println(f());
        }
    }
}
