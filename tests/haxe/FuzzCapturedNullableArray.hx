class Holder {
	public var f:Void->Void;
	public var d:Float = 0.25;
	public function new() {}
}

class FuzzCapturedNullableArray {
	static function main() {
		var angles:Array<Null<Float>> = [null];
		var mode = Std.parseInt("1");
		var o = new Holder();
		o.f = function() {
			var v:Null<Float>;
			if (mode > 0) {
				if (o.d > 0.1) v = -o.d; else v = 3.14 + o.d;
			} else
				v = null;
			angles[0] = v;
		};
		o.f();
		Sys.println(angles[0]);
	}
}
