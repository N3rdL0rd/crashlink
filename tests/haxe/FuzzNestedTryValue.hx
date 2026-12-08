class FuzzNestedTryValue {
	static function main() {
		var v2:String = "123";
		v2 = "x y";
		Sys.println(Std.string((try (try (if (Std.parseInt("1") == 0) throw v2 else "Zed") catch (e3:haxe.Exception) e3.message) catch (e4:haxe.Exception) e4.message)));
	}
}
