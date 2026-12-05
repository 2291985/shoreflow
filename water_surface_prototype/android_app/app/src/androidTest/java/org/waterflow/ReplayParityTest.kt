package org.waterflow

import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import org.waterflow.engine.GoldenReplay

@RunWith(AndroidJUnit4::class)
class ReplayParityTest {
    @Test
    fun frozenStage1PairsMatchNativeJni() {
        val result = GoldenReplay.run(InstrumentationRegistry.getInstrumentation().targetContext)
        assertTrue(result.toString(), result.getBoolean("ok"))
        val cases = result.getJSONArray("cases")
        assertEquals(2, cases.length())
        for (i in 0 until cases.length()) {
            val fixture = cases.getJSONObject(i)
            assertTrue(fixture.getInt("cells") > 0)
            assertTrue(fixture.getDouble("max_dx_err") <= .001)
            assertTrue(fixture.getDouble("max_ncc_err") <= .00001)
            assertTrue(fixture.getDouble("max_speed_err") <= .0001)
        }
        val variable = cases.getJSONObject(1).getJSONArray("pair_dt_ns")
        assertEquals(listOf(60_000_000L, 120_000_000L, 60_000_000L),
            (0 until variable.length()).map { variable.getLong(it) })
    }
}
