package com.filmfoundry.platform

import android.content.Context
import android.hardware.Sensor
import android.hardware.SensorEvent
import android.hardware.SensorEventListener
import android.hardware.SensorManager
import android.view.Surface
import kotlin.math.*

/** Foreground-only pose. No camera, bath recorder or media state is consulted. */
class PlatePoseSensor(context: Context,private val rotation: ()->Int,
    private val onMatrix: (FloatArray)->Unit): SensorEventListener,AutoCloseable {
    private val manager=context.getSystemService(Context.SENSOR_SERVICE) as? SensorManager
    private val matrix=FloatArray(9)
    private val display=FloatArray(9)
    private val delta=FloatArray(9)
    private val vector=FloatArray(4)
    private val next=FloatArray(9)
    private var previous=0L
    private var source: Sensor?=null

    fun start(): Boolean {
        close()
        val sensors=manager ?: return false
        for(type in intArrayOf(Sensor.TYPE_GAME_ROTATION_VECTOR,Sensor.TYPE_ROTATION_VECTOR,Sensor.TYPE_GYROSCOPE)) {
            val sensor=sensors.getDefaultSensor(type) ?: continue
            if(runCatching { sensors.registerListener(this,sensor,SensorManager.SENSOR_DELAY_GAME) }.getOrDefault(false)) {
                source=sensor
                return true
            }
        }
        return false
    }

    override fun onSensorChanged(event: SensorEvent) {
        if(event.sensor!=source || event.values.size<3) return
        if(event.sensor.type==Sensor.TYPE_GYROSCOPE) integrate(event)
        else SensorManager.getRotationMatrixFromVector(matrix,event.values)
        val x: Int;val y: Int
        when(rotation()) {
            Surface.ROTATION_90 -> { x=SensorManager.AXIS_Y;y=SensorManager.AXIS_MINUS_X }
            Surface.ROTATION_180 -> { x=SensorManager.AXIS_MINUS_X;y=SensorManager.AXIS_MINUS_Y }
            Surface.ROTATION_270 -> { x=SensorManager.AXIS_MINUS_Y;y=SensorManager.AXIS_X }
            else -> { onMatrix(matrix);return }
        }
        if(SensorManager.remapCoordinateSystem(matrix,x,y,display)) onMatrix(display)
    }

    // Only for devices without a fused rotation vector. Integrate in the local
    // frame, discard gaps and periodically restore orthogonality.
    private fun integrate(event: SensorEvent) {
        val last=previous
        previous=event.timestamp
        if(last==0L) {
            matrix.fill(0f);matrix[0]=1f;matrix[4]=1f;matrix[8]=1f
            return
        }
        val dt=(event.timestamp-last)*1e-9
        if(dt<=0.0 || dt>.15) return
        val v=event.values
        val speed=sqrt((v[0]*v[0]+v[1]*v[1]+v[2]*v[2]).toDouble())
        if(!speed.isFinite() || speed<.002) return
        val half=speed*dt*.5
        for(i in 0..2) vector[i]=(v[i]*sin(half)/speed).toFloat()
        vector[3]=cos(half).toFloat()
        SensorManager.getRotationMatrixFromVector(delta,vector)
        for(row in 0..6 step 3) for(c in 0..2)
            next[row+c]=matrix[row]*delta[c]+matrix[row+1]*delta[c+3]+matrix[row+2]*delta[c+6]
        fun normalize(start: Int) {
            val length=sqrt(next[start]*next[start]+next[start+1]*next[start+1]+next[start+2]*next[start+2])
            for(i in start..start+2) next[i]/=length
        }
        normalize(0)
        val dot=next[0]*next[3]+next[1]*next[4]+next[2]*next[5]
        for(i in 0..2) next[3+i]-=next[i]*dot
        normalize(3)
        next[6]=next[1]*next[5]-next[2]*next[4]
        next[7]=next[2]*next[3]-next[0]*next[5]
        next[8]=next[0]*next[4]-next[1]*next[3]
        next.copyInto(matrix)
    }

    override fun onAccuracyChanged(sensor: Sensor?,accuracy: Int)=Unit
    override fun close() {
        source=null;previous=0L
        manager?.unregisterListener(this)
    }
}
