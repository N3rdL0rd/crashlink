typedef Big = {?power:Null<Float>, ?outer:Null<Int>, ?key:Null<Int>, inner:Int};
typedef Small = {?outer:Null<Int>, ?key:Null<Int>, inner:Int};

class FuzzNativeArrayStruct {
	static function main() {
		var a = new hl.NativeArray<Big>(2);
		var s:Small = {inner: 1};
		a[0] = cast s;
		a[1] = {inner: 2, power: 1.5};
		Sys.println(a[0].inner + a[1].inner);
	}
}
