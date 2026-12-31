# ERP integration stage 8 — EasyBoss Tools

Owner review: keep the existing EasyBoss Tools full read/write grant and legacy read grant unchanged. No separate integration grant, integration-only tool directory, or single-account configuration is introduced. ChatGPT uses the existing EasyBoss Tools access and catalog as before; credentials remain protected. This does not alter the existing ERP service-to-service authentication, Seller automation, or Business Tools.

Regression test: `test_stage8_preserves_full_easyboss_grant` verifies the original OAuth metadata, full tool directory and access to both synthetic active accounts. No production mutation, deployment or cutover is performed.
