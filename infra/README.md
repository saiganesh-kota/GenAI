# AWS CDK scaffold

This directory contains a TypeScript AWS CDK application scaffold. It currently defines no AWS resources and is not part of the Docker Compose deployment.

From this directory, install dependencies with `npm ci`, then run:

- `npm run build` to type-check the CDK app.
- `npm test` to run the Jest tests.
- `npx cdk synth` to synthesize the current (empty) stack.

Review and configure the stack before deploying it to an AWS account.
