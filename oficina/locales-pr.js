// La Oficina abre en español. Las claves del diálogo también están disponibles en inglés.
const LOCALES_PR={
 es:{
  cambios:"Pedir cambios",rechazar:"Rechazar",texto:"Describe los cambios",motivo:"Motivo del rechazo",
  aviso:"El comentario se publica en GitHub. En ARQ, el repositorio es público.",
  cancelar:"Cancelar",enviar:"Enviar orden",maximo:"Escribe entre 1 y 2.000 caracteres.",
  enviarError:"No se pudo confirmar el envío. Comprueba el PR en GitHub o reintenta.",
  ventana:"Confirma el rechazo en la ventana del Mac (60 segundos).",
  pedida:"Pedido · orden enviada a GitHub",recogida:"Recogido · la factoría ha respondido en el PR",
  terminada:"Recogido · la factoría ha respondido en el PR",desconocida:"No se pudo comprobar el estado de la orden",
  siguiente:"Revisa los cambios del PR y decide desde aquí"
 },
 en:{
  cambios:"Request changes",rechazar:"Reject",texto:"Describe the changes",motivo:"Reason for rejection",
  aviso:"The comment will be posted on GitHub. The ARQ repository is public.",
  cancelar:"Cancel",enviar:"Send command",maximo:"Enter between 1 and 2,000 characters.",
  enviarError:"Could not confirm submission. Check the PR on GitHub or retry.",
  ventana:"Confirm the rejection in the Mac dialog (60 seconds).",
  pedida:"Requested · command posted to GitHub",recogida:"Acknowledged · the factory has replied on the PR",
  terminada:"Acknowledged · the factory has replied on the PR",desconocida:"Could not check the command status",
  siguiente:"Review the PR changes and decide here"
 }
};
const TEXTO_PR=LOCALES_PR[document.documentElement.lang]||LOCALES_PR.es;
