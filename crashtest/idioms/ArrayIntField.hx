class ArrayIntField {
    static function main() {
        var c = new ArrayIntFieldC();
        c.nums.push(1); c.nums.push(2); c.nums.push(3);
        Sys.println(c.nums[1] + c.nums.length);
    }
}
class ArrayIntFieldC {
    public var nums:Array<Int>;
    public function new() { nums = []; }
}
