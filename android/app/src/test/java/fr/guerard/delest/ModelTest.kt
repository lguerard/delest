package fr.guerard.delest

import fr.guerard.delest.widget.Figures
import fr.guerard.delest.ui.Filter
import fr.guerard.delest.ui.Sort
import fr.guerard.delest.ui.arrLink
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

private const val GB = 1024.0 * 1024 * 1024

class ModelTest {
    private fun gain(key: String, at: Int, before: Int, after: Int, more: String = "") =
        """{"key":"$key","label":"$key","at":$at,"before":${before * GB},"after":${after * GB}$more}"""

    @Test fun gainsOutliveTheLastResult() {
        val d = Overview.parse(
            """{"titles":{"movie:1":{"result":"nothing","before":1}},"rows":[{"key":"movie:1","poster":"https://p/1.jpg"}],
            "gains":[${gain("movie:1", 1, 80, 30)},${gain("movie:1", 9, 30, 10)},${gain("season:2:1", 5, 60, 20)},
            ${gain("movie:3", 7, 20, 30, ""","long":["director's cut"]""")},${gain("movie:4", 3, 9, 3)}]}""",
        )
        assertEquals(116 * GB, d.saved, 1.0)                       // the longer cut is not a lightening
        assertEquals(listOf(1.0, 3.0, 5.0, 9.0), d.lightened.map { it.at })
        assertEquals(listOf("movie:1", "season:2:1", "movie:1"), d.best.map { it.key })
        assertEquals("https://p/1.jpg", d.known(d.best[0]).poster)
    }

    @Test fun olderServerWithoutGains() {
        val d = Overview.parse("""{"titles":{"movie:1":{"result":"imported","before":${50 * GB},"after":${20 * GB}}}}""")
        assertNull(d.gains)
        assertEquals(30 * GB, d.saved, 1.0)
        assertTrue(d.best.isEmpty())
    }

    @Test fun links() {
        val film = Item(key = "movie:1", kind = "movie", label = "", slug = "a b")
        assertEquals("http://nas:7878/movie/a%20b", arrLink("http://nas:8098", film, emptyMap()))
        val d = Overview.parse("""{"links":{"movie":"https://radarr.example/x","season":""}}""")
        assertEquals("https://radarr.example/x/movie/a%20b", arrLink("http://nas:8098", film, d.links))
        assertEquals("http://nas:8989/series/s", arrLink("http://nas:8098", Item(key = "season:1:1", kind = "season", label = "", slug = "s"), d.links))
        assertTrue(Overview.parse("""{"links":{"movie":"javascript:alert(1)"}}""").links.isEmpty())
    }

    @Test fun pause() {
        val old = Overview.parse("""{"status":{"paused":{"Radarr":5}}}""")       // indexers down, not a pause
        assertNull(old.status.stoppedAt)
        assertEquals(false, old.status.canStop)
        assertNull(old.version)
        val running = Overview.parse("""{"version":"a1","status":{"stopped_at":null}}""")
        assertNull(running.status.stoppedAt)
        assertTrue(running.status.canStop)
        assertEquals("a1", running.version)
        assertEquals(12.0, Overview.parse("""{"status":{"stopped_at":12}}""").status.stoppedAt!!, 0.0)
    }

    @Test fun space() {
        val d = Overview.parse(
            """{"settings":{"ratio":0.6},"disks":[{"free":${412 * GB},"paths":["/films","/series"]}],"low_space":false,
            "potential":{"bytes":${900 * GB},"titles":12,"lightened":4,"tried":20},
            "ratio_preview":[{"pct":50,"queue":8,"near":0,"near_bytes":0},{"pct":60,"queue":12,"near":0,"near_bytes":0},
            {"pct":70,"queue":15,"near":5,"near_bytes":${84 * GB}}]}""",
        )
        assertEquals(412 * GB, d.disks.single().free, 1.0)
        assertEquals(12, d.potential!!.titles)
        assertEquals(" · +5 titres, ~84,0 Go", d.ratioEffect(70))
        assertEquals(" · 4 titres de moins à vérifier", d.ratioEffect(50))
        assertEquals("", d.ratioEffect(60))
        assertEquals("", Overview.parse("{}").ratioEffect(70))
    }

    @Test fun filters() {
        fun film(i: Int, gb: Int, more: String = "") = """{"key":"movie:$i","label":"Film $i","size":${gb * GB}$more}"""
        val d = Overview.parse(
            """{"rows":[${film(1, 30, ""","resolution":2160,"weight":3,"checked_at":50""")},${film(2, 80, ""","resolution":1080,"weight":1""")},
            ${film(3, 5, ""","resolution":576,"weight":2,"rejected":1,"checked_at":20""")},{"key":"season:4:1","label":"Série","size":${50 * GB}}],
            "gains":[${gain("movie:3", 1, 9, 5)}]}""",
        )
        fun keys(f: Filter) = f.apply(d.rows, d).map { it.key.substringAfter(":").substringBefore(":") }.joinToString("")
        assertEquals("1234", keys(Filter()))
        assertEquals("2413", keys(Filter(sort = Sort.SIZE)))
        assertEquals("1324", keys(Filter(sort = Sort.WEIGHT)))
        assertEquals("3124", keys(Filter(sort = Sort.OLD)))
        assertEquals("1324", keys(Filter(sort = Sort.RECENT)))
        assertEquals("3124", keys(Filter(sort = Sort.GAIN)))
        assertEquals("1", keys(Filter(resolution = 2160)))
        assertEquals("3", keys(Filter(resolution = 720)))
        assertEquals("24", keys(Filter(minGb = 40)))
        assertEquals("3", keys(Filter(rejected = true)))
        assertEquals("4", keys(Filter(query = "séri")))
    }

    @Test fun widget() {
        val d = Overview.parse(
            """{"version":"ab","status":{"stopped_at":12},"pending":[{"key":"movie:1"}],
            "rows":[{"key":"movie:1","status":"pending"},{"key":"movie:2","status":"checked"},{"key":"movie:3","status":"candidate"},
            {"key":"movie:4","status":"candidate"},{"key":"movie:5","status":"excluded"}],"gains":[${gain("movie:9", 1, 9, 5)}]}""",
        )
        val f = Figures.of(d, 1000.0)
        assertEquals(4 * GB.toDouble(), f.saved, 1.0)
        assertEquals("2 titres sur 4", f.progressText)
        assertEquals("1 remplacement en cours", f.pendingText)
        assertEquals("En pause", f.stopped)
        assertEquals(f, Figures.parse(f.json()))
        assertEquals(null, Figures.parse(null))
        assertEquals(null, Figures.parse("{"))
        assertTrue(f.seen(1010.0).startsWith("à "))
        assertTrue(f.seen(1000.0 + 3 * 86400).startsWith("le "))
    }
}
