class FuzzTryValueConst {
	static function main() {
		for (i0 in 0...2) {
			Sys.println(Std.string((try (if (false) throw i0 else "caf\u00e9") catch (e2:Dynamic) Std.string(e2))));
		}
	}
}
