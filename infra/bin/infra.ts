#!/usr/bin/env node
import * as cdk from 'aws-cdk-lib/core';
import { InfraStack } from '../lib/infra-stack';

const app = new cdk.App();

new InfraStack(app, 'ProcurePriceStack', {
  env: {
    account: '830550549194',
    region: 'ap-south-1'
  }
});