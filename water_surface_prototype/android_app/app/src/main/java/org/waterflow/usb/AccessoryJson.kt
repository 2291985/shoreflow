package org.waterflow.usb

import org.json.JSONArray
import org.json.JSONObject

internal fun accessoryStateJson(state: String) = JSONObject().put("state", state)

internal fun accessoryJson(snapshot: AccessorySnapshot, now: Long, interval: Long): JSONObject {
    val fit = snapshot.fit
    val synced = fit?.accepts(now, interval) == true
    val usableFit = fit?.takeIf { synced }
    val reason = when {
        interval == 0L && fit != null -> "camera_cadence_unavailable"
        fit != null && !synced -> "clock_error_budget"
        else -> snapshot.syncReason
    }
    val origin = snapshot.origin
    val hello = snapshot.hello
    val gap = snapshot.lastGap
    val shake = snapshot.lastShake
    val imu = snapshot.imu
    val range = snapshot.range
    return accessoryStateJson(if (synced) "synced" else "sync_pending")
        .put("reason", reason)
        .put("protocol", "frame-v1")
        .put("connection_epoch", snapshot.connectionEpoch)
        .put("device_id", origin?.deviceId ?: JSONObject.NULL)
        .put("boot_id", origin?.bootId ?: JSONObject.NULL)
        .put("host_clock", "android_elapsed_realtime_ns")
        .put("camera_clock_association", "unverified")
        .put("frame_interval_ns", interval.takeIf { it > 0 } ?: JSONObject.NULL)
        .put("clock", fit?.json() ?: JSONObject.NULL)
        .put("hello", hello?.let {
            JSONObject().put("fw_ver", it.version).put("caps", it.caps)
                .put("axis_map", JSONArray(it.axes)).put("laser_baseline_01mm", it.baseline01mm)
        } ?: JSONObject.NULL)
        .put("imu", imu?.json(usableFit) ?: JSONObject.NULL)
        .put("range", range?.json(usableFit) ?: JSONObject.NULL)
        .put("last_shake", shake?.takeIf {
            now - it.stamp.receivedNs in 0..5 * UsbClock.SECOND_NS &&
                usableFit != null && snapshot.lastShakeFit?.accepts(it.stamp.receivedNs, interval) == true
        }?.let {
            val shakeFit = checkNotNull(snapshot.lastShakeFit)
            it.json(shakeFit).put("received_age_ms", (now - it.stamp.receivedNs) / 1_000_000.0)
        } ?: JSONObject.NULL)
        .put("transport", JSONObject().put("missing_frames", snapshot.missing)
            .put("duplicate_frames", snapshot.duplicates).put("late_frames", snapshot.late)
            .put("crc_errors", snapshot.crcErrors).put("header_errors", snapshot.headerErrors)
            .put("discarded_bytes", snapshot.discardedBytes)
            .put("last_sequence_gap", gap?.let {
                JSONObject().put("first", it.first).put("last", it.last).put("count", it.count)
            } ?: JSONObject.NULL))
        .put("shutters", JSONArray(snapshot.shutters.map { event ->
            val eventFit = event.fit?.takeIf { synced && it.accepts(event.stamp.receivedNs, interval) }
            val eventStamp = event.stamp.json(eventFit)
            eventStamp.put("source", if (event.source == 0) "panel" else "remote_3_5mm")
                .put("steady", event.steady)
                .put("pitch_deg", event.pitchCdeg?.div(100.0) ?: JSONObject.NULL)
                .put("clock", eventFit?.json() ?: JSONObject.NULL)
                .put("range", event.range?.json(eventFit) ?: JSONObject.NULL)
        }))
}

private fun ClockFit.json() = JSONObject().put("a", a).put("offset_ns", offsetNs)
    .put("drift_ppm", (a - 1.0) * 1_000_000).put("sample_count", sampleCount)
    .put("fit_sample_count", selectedCount).put("p95_residual_ns", p95ResidualNs)
    .put("p95_net_rtt_ns", p95NetRttNs).put("latest_net_rtt_ns", latestNetRttNs)
    .put("estimated_uncertainty_ns", uncertaintyNs).put("valid_until_host_ns", validUntilNs.toString())
    .put("latest_exchange", JSONObject().put("h1_ns", latestExchange.h1Ns.toString())
        .put("m2_us", latestExchange.m2Us.toString()).put("m3_us", latestExchange.m3Us.toString())
        .put("h4_ns", latestExchange.h4Ns.toString()))

private fun SensorStamp.json(fit: ClockFit?): JSONObject {
    val mapped = fit?.hostNs(tickUs)?.takeIf {
        it > 0 && it <= receivedNs + fit.uncertaintyNs && receivedNs - it <= 250_000_000L
    }
    return JSONObject().put("mcu_tick_us", tickUs.toString()).put("seq", sequence)
        .put("flags", flags).put("received_host_ns", receivedNs.toString())
        .put("mapped_host_ns", mapped?.toString() ?: JSONObject.NULL)
}

private fun ImuReading.json(fit: ClockFit?) = stamp.json(fit)
    .put("pitch_deg", pitchCdeg / 100.0).put("roll_deg", rollCdeg / 100.0).put("steady", steady)

private fun RangeReading.json(fit: ClockFit?) = stamp.json(fit)
    .put("distance_mm", distanceMm).put("strength", strength).put("temperature_cdeg", tempCdeg)
