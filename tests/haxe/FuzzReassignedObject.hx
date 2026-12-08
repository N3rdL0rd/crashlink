typedef Pt0 = {?tag:String, y:Int, name:Int, ratio:Float, inner:{var k:Int; var s:String;}};

typedef Pt1 = Pt0 & {?id:Int};

class FuzzReassignedObject {
	public static function showAnon0(p:{var k:Int; var s:String;}):String {
		return "{k=" + Std.string(p.k) + ", s=" + Std.string(p.s) + "}";
	}
	public static function showAnon1(p:Pt0):String {
		return "{tag=" + (p.tag == null ? "null" : Std.string(p.tag)) + ", y=" + Std.string(p.y) + ", name=" + Std.string(p.name) + ", ratio=" + Std.string(p.ratio) + ", inner=" + FuzzReassignedObject.showAnon0(p.inner) + "}";
	}
	public static function showAnon2(p:Pt1):String {
		return "{tag=" + (p.tag == null ? "null" : Std.string(p.tag)) + ", y=" + Std.string(p.y) + ", name=" + Std.string(p.name) + ", ratio=" + Std.string(p.ratio) + ", inner=" + FuzzReassignedObject.showAnon0(p.inner) + ", id=" + (p.id == null ? "null" : Std.string(p.id)) + "}";
	}
	static function main() {
		try {
			var sc0 = ('x${true})a=${Std.parseFloat("0.25")} (' + ("q\"uote") + ': ');
			var acc0 = 0;
			for (i0 in 0...sc0.length) {
				acc0 = ((acc0 * 31) + (sc0.charCodeAt(i0) ?? 0)) & 0xffff;
			}
			var wide0:Pt1 = (false ? ({y: (Std.parseInt("12") ?? 0), id: 123456, tag: sc0, inner: ({k: --acc0, s: sc0}), ratio: Std.parseFloat("1.5"), name: (Std.parseInt("0x1F") ?? 0)}) : ({name: 123456, tag: '$$5', y: (Std.parseInt("12") ?? 0), id: 7, inner: ({k: 10, s: sc0}), ratio: 1e3}));
			var narrow0:Pt0 = wide0;
			Sys.println(FuzzReassignedObject.showAnon1(narrow0));
			acc0 >>>= 2;
			narrow0 = (true ? ({y: acc0, ratio: wide0.ratio, name: 3, tag: sc0, inner: narrow0.inner}) : ({y: acc0--, name: 100, ratio: Std.parseFloat("42"), tag: "", inner: ({s: sc0, k: narrow0.y})}));
			wide0.y += "caf\u00e9".indexOf("l", ((((wide0 : Dynamic).name) : Int) & 7));
			var dyn0:Dynamic = wide0;
			dyn0.ratio = Math.sqrt(Math.abs(narrow0.ratio));
			Sys.println(Std.string(wide0.ratio));
			final v0 = StringTools.trim(narrow0.inner.s);
			narrow0 = wide0;
			Sys.println(Std.string(0.001));
			acc0 <<= 2;
			Sys.println(FuzzReassignedObject.showAnon1(narrow0));
			var v1:Array<Int> = ({ var t0:Array<String> = [v0, sc0, "", ((narrow0.tag ?? sc0) : String)]; t0.map(function(x0:String):Int return 100); });
			wide0.tag = null;
			if (v1.length < 6) v1.insert((Std.int(narrow0.ratio) & 7) % (v1.length + 1), Std.int(v1[(((((wide0.id ?? (((narrow0 : Dynamic).y) : Int)) : Int)) & 0x7fffffff) % v1.length)] / 3));
			Sys.println(Std.string(acc0));
		} catch (e:Dynamic) {
			Sys.println("uncaught: " + Std.string(e));
		}
	}
}
