import React, { useEffect } from 'react';
import { Stack } from 'expo-router';
import { StatusBar } from 'expo-status-bar';
import { FallCountdownModal } from '../src/components/FallCountdownModal';
import { transportManager } from '../src/services/transportManager';

export default function RootLayout() {
  useEffect(() => {
    transportManager.start();
    return () => {
      transportManager.stopAll();
    };
  }, []);

  return (
    <>
      <StatusBar style="light" />
      <Stack screenOptions={{ headerShown: false, contentStyle: { backgroundColor: '#0b1120' } }}>
        <Stack.Screen name="(tabs)" />
      </Stack>
      <FallCountdownModal />
    </>
  );
}
