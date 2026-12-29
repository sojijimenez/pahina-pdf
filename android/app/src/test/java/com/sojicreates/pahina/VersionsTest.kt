package com.sojicreates.pahina

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class VersionsTest {
    @Test fun compares() {
        assertTrue(Versions.isNewer("v1.10.0", "1.9.0"))
        assertTrue(Versions.isNewer("1.1", "1.0.5"))
        assertTrue(Versions.isNewer("1.1.0", "1.1.0-beta.2"))
        assertTrue(Versions.isNewer("v1.1.0-beta.2", "1.1.0-beta.1"))
        assertTrue(Versions.isNewer("v1.1.0-beta.1", "1.0.0"))
        assertFalse(Versions.isNewer("1.0.0", "1.0.0"))
        assertFalse(Versions.isNewer("v1.0", "1.0.0"))
        assertFalse(Versions.isNewer("1.1.0-beta.1", "1.1.0"))
        assertFalse(Versions.isNewer("latest", "1.0.0"))
        assertFalse(Versions.isNewer("", "1.0.0"))
    }

    @Test fun picksTheNewestRelease() {
        val json = """[{"tag_name": "v1.0.0"},{"tag_name":"v1.2.0-beta.1"},{"tag_name":"nightly"},{"tag_name":"v1.1.0"}]"""
        assertEquals("1.2.0-beta.1", Versions.newest(json))
        assertNull(Versions.newest("[]"))
        assertNull(Versions.newest("{\"message\":\"Not Found\"}"))
    }
}
