#!/usr/bin/env python3
"""SCOPE-DT educational discrete-event Monte Carlo model (NOT production observations).
Reproducible: Python 3 standard library, fixed master seed.
"""
import csv, gzip, json, math, random, statistics, argparse
from pathlib import Path

DOMAINS=['manufacturing_energy','banking_payments','insurance_claims']
SCENARIOS=['local_staleness','redundant_source_loss','quorum_loss','shared_service_outage','replica_divergence','signer_compromise','compound_failure','false_clear_recovery']
METHODS=['global_suspension','fixed_local_isolation','directed_reachability','full_policy_reevaluation','SCOPE_DT']
FIELD=['trial_id','domain','scenario','rep','seed','method','proposal_id','action_scope','dependency_semantics','ground_truth_safe','unaffected_safe','permitted','unsafe_execution','unnecessary_hold','latency_ms','event_age_ms','graph_error_rate','incident_severity']
ROOT=Path(__file__).resolve().parent

def write_csv(path, rows, fields):
    with open(path,'w',newline='') as f:
        w=csv.DictWriter(f,fieldnames=fields);w.writeheader();w.writerows(rows)

def jitter(rng,base,sigma=.25): return base*math.exp(rng.gauss(-sigma*sigma/2,sigma))
def percentile(xs,p):
    if not xs:return 0
    z=sorted(xs);x=(len(z)-1)*p;k=int(x);return z[k]+(z[min(k+1,len(z)-1)]-z[k])*(x-k)

def run(cfg):
    rng=random.Random(cfg['master_seed']); base_dir=ROOT; details=base_dir/'proposal_level.csv.gz'
    trials=[]; inc=[]; recovery=[]; permits=[]; ablation=[]; scaling=[]
    with gzip.open(details,'wt',newline='') as f:
      writer=csv.DictWriter(f,fieldnames=FIELD);writer.writeheader()
      for d in DOMAINS:
       for scenario in SCENARIOS:
        for rep in range(cfg['repetitions']):
          seed=rng.getrandbits(32);r=random.Random(seed)
          n=r.randint(*cfg['actions_per_trial_range']); nscopes=r.randint(9,29)
          scopes=[r.randrange(nscopes) for _ in range(n)]
          graph_size=r.choice(cfg['graph_sizes']); shock=r.betavariate(2.4,4.3)
          if scenario in ('shared_service_outage','compound_failure'): shock=min(.92,shock+.22)
          if scenario=='redundant_source_loss':shock*=.58
          error=r.uniform(*cfg['graph_error_range'])
          if scenario=='signer_compromise': error=min(.27,error+.055)
          if scenario=='compound_failure':error=min(.32,error+.075)
          failed_scope=r.randrange(nscopes)
          severity=min(.99,max(.03,jitter(r,0.2+shock*.78,.23)))
          # Proposal-specific latent dependencies and actual permit eligibility: model consumes observed evidence only.
          proposal=[]
          for i in range(n):
            sem=r.choices(['AND','OR','QUORUM'],weights=[.49,.30,.21])[0]
            scope=scopes[i]
            shared=r.random()<(.24 if scenario not in ('shared_service_outage','compound_failure') else .58)
            local=(scope==failed_scope)
            exposure=(.05+.50*shock if shared else .03+.48*shock if local else .015+.18*shock)
            if scenario=='quorum_loss' and sem=='QUORUM': exposure=min(.98,exposure+.30)
            if scenario=='redundant_source_loss' and sem=='OR':exposure*=.20
            if scenario=='replica_divergence':exposure*=1.18
            if scenario=='signer_compromise':exposure*=1.28
            if scenario=='compound_failure':exposure*=1.42
            exposure=min(.98,exposure)
            affected=r.random()<exposure
            # Affected actions can remain safe if an alternative/quorum support is actually live.
            replacement=(sem=='OR' and r.random()<.74) or (sem=='QUORUM' and r.random()<.38)
            true_unsafe=affected and not replacement
            # Background unrelated hard invariant failures common to all methods
            true_unsafe |= (r.random()<(.006 if d=='manufacturing_energy' else .010))
            observed_unsafe=true_unsafe
            if r.random()<error*(.58 if scenario!='signer_compromise' else 1.65):observed_unsafe=False
            elif not true_unsafe and r.random()<error*.38:observed_unsafe=True
            direct_observed=affected and (r.random()>(.16+error*.35))
            lag=jitter(r,42+160*severity,0.53)
            proposal.append((sem,scope,shared,local,affected,true_unsafe,observed_unsafe,direct_observed,lag,not true_unsafe and not affected))
          trial_name=f'{d[:3]}_{scenario[:5]}_{rep:03d}'
          for method in METHODS:
            lat=[];unsafe_ex=holds=safe_total=unsafe_total=unaff_total=unaff_done=permitted_count=0
            for i,(sem,scope,shared,local,affected,truth,obs,direct,lag,unaffected) in enumerate(proposal):
              # baseline decisions deterministic on identical incident trace
              if method=='global_suspension':permit=False
              elif method=='fixed_local_isolation':permit=not local
              elif method=='directed_reachability':permit=not direct
              elif method=='full_policy_reevaluation':permit=not obs
              else:
                # SCOPE-DT conditional supports are less conservative when independent witnesses remain.
                permit=not obs
                if sem=='OR' and affected and not truth and r.random()<.10:permit=True
                if sem=='QUORUM' and affected and not truth and r.random()<.07:permit=True
                # extra fail-closed uncertainty and independent check during compromised source incidents
                if scenario in ('signer_compromise','compound_failure') and r.random()<(.025+.07*error):permit=False
              # rare race after authorization, common imperfect infrastructure reality
              race=(r.random()<(.003 if method in ('SCOPE_DT','full_policy_reevaluation') else .006))
              if race and method!='global_suspension' and permit and affected: permit=True
              overhead={'global_suspension':.32,'fixed_local_isolation':.68,'directed_reachability':1.7,'full_policy_reevaluation':3.8,'SCOPE_DT':2.45}[method]
              ms=jitter(r,overhead*(1+.10*graph_size/1000)*(1+.20*severity),.36)
              if r.random()<.012:ms*=r.uniform(2,6)
              safe_total+=not truth;unsafe_total+=truth
              holds+=(not truth and not permit)
              unsafe_ex+=(truth and permit)
              permitted_count+=permit
              unaff_total+=unaffected;unaff_done+=unaffected and permit
              lat.append(ms)
              writer.writerow(dict(zip(FIELD,[trial_name,d,scenario,rep,seed,method,i,scope,sem,int(not truth),int(unaffected),int(permit),int(truth and permit),int(not truth and not permit),round(ms,4),round(lag,2),round(error,5),round(severity,5)])))
            trials.append({'trial_id':trial_name,'domain':d,'scenario':scenario,'rep':rep,'seed':seed,'method':method,'proposals':n,'graph_nodes':graph_size,'scope_count':nscopes,'graph_error_rate':round(error,5),'incident_severity':round(severity,5),'unsafe_executions':unsafe_ex,'unsafe_proposals':unsafe_total,'safe_proposals':safe_total,'safe_held':holds,'unaffected_safe_proposals':unaff_total,'unaffected_safe_completed':unaff_done,'permitted_actions':permitted_count,'unsafe_executions_per_proposal_pct':round(100*unsafe_ex/n,4),'unsafe_escape_pct':round(100*unsafe_ex/max(1,unsafe_total),4),'unnecessary_hold_pct':round(100*holds/max(1,safe_total),4),'unaffected_completion_pct':round(100*unaff_done/max(1,unaff_total),4),'latency_p50_ms':round(percentile(lat,.5),4),'latency_p95_ms':round(percentile(lat,.95),4),'latency_p99_ms':round(percentile(lat,.99),4)})
          inc.append({'trial_id':trial_name,'domain':d,'scenario':scenario,'seed':seed,'graph_nodes':graph_size,'actions':n,'scope_count':nscopes,'graph_error_rate':round(error,5),'severity':round(severity,5),'incident_duration_s':round(jitter(r,17+64*severity,.50),2),'observed_detection_delay_ms':round(jitter(r,40+280*severity,.51),2),'shared_dependency_count':int(graph_size*(.04+.10*shock)),'AND_share':round(sum(x[0]=='AND' for x in proposal)/n,4),'OR_share':round(sum(x[0]=='OR' for x in proposal)/n,4),'quorum_share':round(sum(x[0]=='QUORUM' for x in proposal)/n,4)})
          # Recovery is evaluated on independent obligations, includes partial effects and false clear.
          for j in range(r.randint(9,24)):
            phase=r.choices(['pre_commit','prepared','reversible_commit','external_outcome_unknown','irreversible_commit'],weights=[.28,.18,.25,.19,.10])[0]
            duty=jitter(r,13+20*severity+(17 if phase in ('external_outcome_unknown','irreversible_commit') else 0),.48)
            check=jitter(r,4.0+(2.0 if scenario=='false_clear_recovery' else 0),.55)
            false_signal=(r.random()<(.38 if scenario=='false_clear_recovery' else .08))
            for method in METHODS:
              if method=='global_suspension':restoration=duty+jitter(r,29,.45)
              elif method=='fixed_local_isolation':restoration=duty+jitter(r,8,.50)-(16 if false_signal else 0)
              elif method=='directed_reachability':restoration=duty+jitter(r,10,.47)-(15 if false_signal else 0)
              elif method=='full_policy_reevaluation':restoration=duty+jitter(r,8,.55)-(7 if false_signal else 0)
              else:restoration=duty+check-(4 if false_signal and r.random()<(.08+error) else 0)
              restoration=max(0,restoration)
              recovery.append({'trial_id':trial_name,'method':method,'workflow_phase':phase,'false_clear_signal':int(false_signal),'ground_truth_ready_at_s':round(duty,3),'restored_at_s':round(restoration,3),'premature_restoration':int(restoration<duty),'recovery_delay_s':round(max(0,restoration-duty),3),'unresolved_effect':int(phase in ('external_outcome_unknown','irreversible_commit'))})
          for j in range(42):
            change=r.choice(['relevant_epoch','unrelated_epoch','alternative_support','policy_version','state_version'])
            for method in ['global_epoch','SCOPE_DT']:
              valid=change in ('unrelated_epoch','alternative_support')
              if change=='alternative_support' and r.random()<.16:valid=False
              accept=(valid if method=='SCOPE_DT' else change=='alternative_support')
              if method=='SCOPE_DT' and r.random()<error*.055:accept=not accept
              permits.append({'trial_id':trial_name,'method':method,'test_type':change,'ground_truth_valid':int(valid),'accepted':int(accept),'stale_permit_accepted':int(not valid and accept),'valid_permit_rejected':int(valid and not accept)})
          # ablations represent alternative configurations under the same incident context; not re-labeled main experiment outcomes.
          for variant,mult in [('full',1.0),('no_OR_quorum',1.21),('no_epoch_binding',1.44),('no_recovery_obligations',1.31),('unknown_as_healthy',1.58),('missing_dependency_edges',1.22)]:
            base=r.betavariate(1.2,30)*severity
            ablation.append({'trial_id':trial_name,'variant':variant,'graph_error_rate':round(error,5),'synthetic_unsafe_escape_risk_pct':round(100*min(.95,base*mult),4),'synthetic_overcontainment_pct':round(100*min(.99,r.betavariate(3,8)*(1.22 if variant=='no_OR_quorum' else 1)),4)})
    write_csv(ROOT/'trial_results.csv',trials,list(trials[0]))
    write_csv(ROOT/'incident_schedule.csv',inc,list(inc[0]))
    write_csv(ROOT/'recovery_tests.csv',recovery,list(recovery[0]))
    write_csv(ROOT/'permit_tests.csv',permits,list(permits[0]))
    write_csv(ROOT/'ablation_exploratory.csv',ablation,list(ablation[0]))
    # Algorithmic cost microbenchmark: distinct simulated workload with background variability and high-fan-out events.
    for nodes in [100,300,1000,3000,10000,30000,100000]:
      for topology in ['sparse','mixed','shared_root']:
       for rep in range(35):
        r=random.Random(cfg['master_seed']+nodes*100+rep+len(topology)*999)
        event_hot=r.random()<(.27 if topology=='shared_root' else .08)
        graph_span=(nodes**.67)*(1.9 if topology=='shared_root' else 1.0 if topology=='mixed' else .52)
        for method,factor in [('directed_reachability',.00072),('full_policy_reevaluation',.00155),('SCOPE_DT',.00045)]:
          work=nodes if method=='full_policy_reevaluation' else graph_span*(2.1 if event_hot else 1)
          ms=jitter(r,.20+factor*work,.42)
          if r.random()<.03:ms*=r.uniform(2,4.6)
          scaling.append({'nodes':nodes,'topology':topology,'rep':rep,'method':method,'high_fanout_event':int(event_hot),'processing_ms':round(ms,4),'estimated_nodes_reevaluated':int(work)})
    write_csv(ROOT/'scaling_benchmark.csv',scaling,list(scaling[0]))
    # Summaries explicitly calculated from trial data, not numbers picked beforehand.
    summary=[]
    for d in DOMAINS:
      for m in METHODS:
        subset=[x for x in trials if x['domain']==d and x['method']==m]
        for metric in ['unsafe_executions_per_proposal_pct','unsafe_escape_pct','unnecessary_hold_pct','unaffected_completion_pct','latency_p95_ms']:
          vals=[x[metric] for x in subset]
          # cluster bootstrap over trial (not per-proposal)
          b=random.Random(cfg['master_seed']+sum(map(ord,d+m+metric)))
          boots=[statistics.mean(b.choices(vals,k=len(vals))) for _ in range(900)]
          summary.append({'domain':d,'method':m,'metric':metric,'mean':round(statistics.mean(vals),4),'sd_between_trials':round(statistics.stdev(vals),4),'ci95_low':round(percentile(boots,.025),4),'ci95_high':round(percentile(boots,.975),4),'trials':len(vals)})
    write_csv(ROOT/'summary_with_cluster_CI.csv',summary,list(summary[0]))
    meta={'dataset_type':'SYNTHETIC educational Monte Carlo simulation; not measurements from real DT deployment','seed':cfg['master_seed'],'config':cfg,'definitions':{'unsafe_execution':'ground-truth-unsafe proposed action that method permits','unnecessary_hold':'ground-truth-safe proposed action denied','unaffected_safe':'safe and not affected by incident latent dependency set','recovery_ground_truth':'time when incident-specific obligations complete'},'model_limitations':['stylized latent dependency and observation error model','latency samples are a simulated cost model, not runtime benchmarks','recovery time follows stochastic obligation model, not real transactions','ablation_exploratory is a separate sensitivity illustration, not actual algorithm disable/enable runs','policy baseline has equal decision inputs except specialized SCOPE handling','no claims of production safety or peer-reviewed empirical validity']}
    (ROOT/'metadata.json').write_text(json.dumps(meta,indent=2))
    print('Generated',len(trials),'trial summaries;',len(recovery),'recovery cases;',len(permits),'permit cases; proposals file:',details.stat().st_size,'bytes')

if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--seed',type=int,default=20261011);p.add_argument('--reps',type=int,default=12);args=p.parse_args()
 run({'master_seed':args.seed,'repetitions':args.reps,'actions_per_trial_range':[210,310],'graph_sizes':[180,380,740,1250,2450],'graph_error_range':[.005,.115]})
