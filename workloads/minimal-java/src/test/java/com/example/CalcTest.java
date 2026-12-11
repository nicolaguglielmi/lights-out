package com.example;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;

import org.junit.jupiter.api.Test;

class CalcTest {
    @Test
    void addsTwoNumbers() {
        assertEquals(5, Calc.add(2, 3));
    }

    @Test
    void healthyIsTwoHundredUpToButNotFourHundred() {
        assertFalse(Calc.isHealthy(199));
        assertTrue(Calc.isHealthy(200));
        assertTrue(Calc.isHealthy(399));
        assertFalse(Calc.isHealthy(400));
    }
}
