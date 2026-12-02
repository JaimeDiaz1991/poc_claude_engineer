  ## Fase 2: CONV-6 «Release y despliegue desde Actions»                                                              
                                                                                                                      
  ### Archivos                                                                                                        
                                                                                                                      
   **Archivo**                                           | **Acción**                                                 
  -------------------------------------------------------|------------------------------------------------------------
   scripts/montar-dist.sh                                | Nuevo. Bash portable, porque ubuntu-latest no trae zsh.    
   scripts/publicar.sh                                   | Usa montar-dist.sh . Se mantiene para el despliegue manual.
   .github/workflows/publicar.yml                        | Nuevo.                                                     
   .github/workflows/ci.yml                              | Quitar push: main , que ya cubre publicar.yml .            
   scripts/despachador.py                                | Deja de etiquetar y desplegar, y espera al workflow.       
   tests/test_montar_dist.py , tests/test_despachador.py | Tests.                                                     
   README.md , CLAUDE.md                                 | Nuevo flujo de publicación.                                
                                                                                                                      
  ### Pasos                                                                                                           
                                                                                                                      
  24. scripts/montar-dist.sh [DESTINO] (por defecto dist ), con set -euo pipefail : rm -rf , mkdir -p , cp -R web/.   
  DESTINO/ y cp src/temperatura.py DESTINO/ . Permiso +x en git.                                                      
  25. publicar.sh sustituye su paso 2 por ./scripts/montar-dist.sh , con el comentario «despliegue manual; lo normal  
  es {{publicar.yml}}».                                                                                               
  26. publicar.yml :                                                                                                  
  27. on: push: branches: [main] y workflow_dispatch con el input forzar (booleano: redespliega sin crear un tag).    
  Nunca eventos de PR.                                                                                                
  28. {{concurrency: { group: produccion, cancel-in-progress: false }}}.                                              
  29. permissions: contents: read a nivel de workflow.                                                                
  30. Job comprobar ( timeout-minutes: 5 ): checkout con fetch-depth: 0 . Lee VERSION y ejecuta git ls-remote --exit- 
  code --tags origin "refs/tags/v$V" . Salidas: version y publicar .                                                  
  31. Job tests : uses: ./.github/workflows/ci.yml , con if: needs.comprobar.outputs.publicar == 'true' .             
  32. Job publicar ( needs: [comprobar, tests] , timeout-minutes: 15 , permissions: contents: write , {{environment: {
  name: produccion, url: https://poc-conversor.agentes-lab.workers.dev https://poc-conversor.agentes-lab.workers.dev/ 
  }}}):                                                                                                               
      1. checkout de github.sha ;                                                                                     
      2. ./scripts/montar-dist.sh ;                                                                                   
      3. cloudflare/wrangler-action (por SHA, v3) con {{apiToken: ${{ secrets.CLOUDFLARE_API_TOKEN }}}}, {{accountId: 
      ${{ secrets.CLOUDFLARE_ACCOUNT_ID }}}} ( **secretos del environment** ), wranglerVersion: "4" y command: deploy ;
      4. **después** de desplegar, salvo con forzar : gh release create "v$V" --target "$GITHUB_SHA" --title "v$V" -- 
      generate-notes con {{GH_TOKEN: ${{ github.token }}}}. Este comando crea también el tag. Debe ser idempotente: si
      la release ya existe, no falla;                                                                                 
      5. resumen en $GITHUB_STEP_SUMMARY .                                                                            
                                                                                                                      
                                                                                                                      
  El orden es desplegar y después etiquetar, así que el tag significa «desplegado». Un re-run reintenta.              
                                                                                                                      
  • Nota: la ruleset de CONV-5 protege la rama main , no los tags, así que el GITHUB_TOKEN puede crear el tag. Si más 
  adelante se añade una ruleset de tags v* , hay que dar bypass a GitHub Actions.                                     
                                                                                                                      
  33. Despachador:                                                                                                    
  34. publicar() sube VERSION , crea el PR y llama a esperar_fusion (fase 1), que devuelve sha_merge . Se eliminan el 
  tag, la release y publicar.sh .                                                                                     
  35. Funciones puras:                                                                                                
  36. elegir_run(runs, sha) : filtra por headSha == sha y event == "push" , y se queda con el createdAt más reciente; 
  37. estado_run(run) : si status != completed , pendiente; si success , ok; el resto, incluido cancelled , fallo.    
  38. esperar_publicacion(sha, cwd, *, ejecutar, dormir, reloj) :                                                     
  39. sondea gh run list --workflow publicar.yml --commit SHA --json databaseId,headSha,event,status,conclusion,      
  createdAt,url ;                                                                                                     
  40. espera como máximo 3 min a que aparezca el run y 30 min a que termine;                                          
  41. al final verifica la release con gh release view v{nueva }.                                                     
  42. ErrorPublicacion : el código ya está en main , así que bloquear()  **no** devuelve el ticket a «Tareas por      
  hacer». Le pone la etiqueta bloqueado y comenta con el enlace al run para relanzarlo y cerrarlo a mano.             
  43. Documentación: el Mac ya no necesita wrangler login para el despachador.                                        
                                                                                                                      
  ### Tests                                                                                                           
                                                                                                                      
  • tests/test_montar_dist.py : ejecuta el script con un tmpdir ( skipUnless(shutil.which("bash")) ). Comprueba que   
  están index.html , sw.js y temperatura.py , que el contenido es idéntico al original y que un segundo montaje limpia
  los restos.                                                                                                         
  • tests/test_despachador.py :                                                                                       
      • elegir_run : sin runs, otro sha, un workflow_dispatch ignorado, varios runs;                                  
      • estado_run : todas las combinaciones;                                                                         
      • esperar_publicacion : aparece tarde y termina en ok; nunca aparece; cancelled ;                               
      • publicar() ya no invoca git tag , gh release create ni publicar.sh ;                                          
      • bloquear() con ErrorPublicacion no mueve el ticket a «Por hacer».                                             
                                                                                                                      
                                                                                                                      
  ### Riesgos                                                                                                         
                                                                                                                      
  • Concurrency: solo se conserva **un** run pendiente por grupo, así que con tres pushes seguidos se cancela el del  
  medio. El despachador es secuencial y, si pasa, se recupera con workflow_dispatch . Documentarlo.                   
  • Un push a main sin subir VERSION no despliega. Es intencionado, y para redesplegar está forzar .                  
  • Secretos del environment: solo se exponen a jobs que corren en main . Ningún PR de fork puede leerlos.            
                                                                                                                      
  View this issue on Jira: https://jaime-is-a-dev.atlassian.net/browse/CONV-5                                         
